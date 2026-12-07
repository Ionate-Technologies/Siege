"""The pure, deterministic fleet generator (architecture section 2).

`generate_fleet` builds a `FleetSpec` from a seed, a rung and a catalogue. It uses one
`random.Random` seeded from a stable hash of `(seed, rung id)`, walks registries in sorted-id
order, and never consults `hash()`, set ordering, the clock or uuid, so the same inputs always
give a byte-identical spec. Only `implemented` plugins are eligible.

Selection rules (Phase 0; Phase 1 widens them):

- One bastion host plus one host per distinct non-bastion service; hosts are named after their
  service's role (`web`, `api`, ...), with `-2`, `-3` suffixes on collisions.
- One entry, on a host running a service in its `applies_to_services`.
- Footholds are distinct plugins, all on the entry's host, each requiring only capabilities
  the entry's session grants (`grants_capabilities` intersected with the service's
  `provides`).
- Noise items are distinct plugins, each on a host that `provides` what it requires.
- One playbook whose mode matches the rung and which supports an implemented goal.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from string import Template

import yaml
from pydantic import Field, model_validator

from siege._model import FrozenModel
from siege.catalog.partition import CataloguePartition
from siege.catalog.registry import BASTION_ROLE, Catalog
from siege.fleet.spec import (
    IMPLEMENTED_GOALS,
    AttackerSpec,
    BriefSpec,
    EntrySpec,
    FleetSpec,
    FootholdSpec,
    GoalSpec,
    HostSpec,
    NoiseSpec,
)
from siege.rungs import BriefPolicy, RungConfig

__all__ = [
    "BriefTemplate",
    "CatalogueTooSmallError",
    "derive_seed",
    "generate_fleet",
    "load_brief_templates",
]


class CatalogueTooSmallError(ValueError):
    """The (partitioned) catalogue cannot satisfy the rung. The message lists every gap."""


class BriefTemplate(FrozenModel):
    """One alert-style brief. Placeholders: `${ticket}`, and `${host}` under `name_host`."""

    id: str = Field(min_length=1)
    policy: BriefPolicy
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _placeholders(self) -> BriefTemplate:
        template = Template(self.text)
        if not template.is_valid():
            raise ValueError(f"brief {self.id}: invalid placeholder syntax")
        names = set(template.get_identifiers())
        allowed = {"ticket", "host"} if self.policy is BriefPolicy.NAME_HOST else {"ticket"}
        if names - allowed:
            raise ValueError(f"brief {self.id}: placeholders {sorted(names - allowed)} not allowed")
        if self.policy is BriefPolicy.NAME_HOST and "host" not in names:
            raise ValueError(f"brief {self.id}: name_host templates must use ${{host}}")
        return self

    def render(self, *, ticket: str, host: str | None) -> str:
        return Template(self.text).substitute(ticket=ticket, host=host or "")


class _BriefFile(FrozenModel):
    templates: tuple[BriefTemplate, ...]


@cache
def _packaged_briefs_text() -> str:
    return resources.files("siege.fleet").joinpath("briefs.yaml").read_text(encoding="utf-8")


def load_brief_templates(path: Path | None = None) -> dict[BriefPolicy, list[BriefTemplate]]:
    """Brief templates per policy, sorted by id. Defaults to the packaged `briefs.yaml`."""
    text = _packaged_briefs_text() if path is None else path.read_text(encoding="utf-8")
    parsed = _BriefFile.model_validate(yaml.safe_load(text))
    ids = [t.id for t in parsed.templates]
    if len(set(ids)) != len(ids):
        raise ValueError("brief template ids must be unique")
    by_policy: dict[BriefPolicy, list[BriefTemplate]] = {policy: [] for policy in BriefPolicy}
    for template in sorted(parsed.templates, key=lambda t: t.id):
        by_policy[template.policy].append(template)
    return by_policy


def derive_seed(seed: int, rung_id: int) -> int:
    """Stable 64-bit RNG seed for `(seed, rung_id)`; independent of `PYTHONHASHSEED`."""
    digest = hashlib.sha256(f"siege-fleet:{seed}:{rung_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


@dataclass(frozen=True)
class _EntryOption:
    entry: str
    service: str
    footholds: tuple[str, ...]


@dataclass(frozen=True)
class _Plan:
    bastions: tuple[str, ...]
    apps: tuple[str, ...]
    entry_options: tuple[_EntryOption, ...]
    playbooks: tuple[str, ...]


def _plan(rung: RungConfig, catalog: Catalog) -> _Plan:
    """Check the catalogue can satisfy `rung`; raise listing every shortfall if not."""
    services = catalog.services
    implemented = services.implemented_ids()
    bastions = tuple(s for s in implemented if services.spec(s).role == BASTION_ROLE)
    apps = tuple(s for s in implemented if services.spec(s).role != BASTION_ROLE)
    gaps: list[str] = []

    if not bastions:
        gaps.append("no implemented service with role 'bastion'")
    max_hosts = 1 + len(apps)
    if max_hosts < rung.hosts.min:
        gaps.append(
            f"needs at least {rung.hosts.min} hosts, but the catalogue supports at most "
            f"{max_hosts} (one bastion plus one host per distinct implemented service "
            f"{list(apps)}); planned services: {_planned(services.planned_ids())}"
        )

    options: list[_EntryOption] = []
    best = 0
    for entry_id in catalog.entries.implemented_ids():
        entry_spec = catalog.entries.spec(entry_id)
        for service in sorted(entry_spec.applies_to_services):
            if service not in apps:
                continue
            session = set(entry_spec.grants_capabilities) & set(services.spec(service).provides)
            supported = tuple(
                f
                for f in catalog.footholds.implemented_ids()
                if set(catalog.footholds.spec(f).requires_capabilities) <= session
            )
            best = max(best, len(supported))
            if len(supported) >= rung.footholds.min:
                options.append(_EntryOption(entry_id, service, supported))
    if not options:
        gaps.append(
            f"needs at least {rung.footholds.min} distinct footholds installable through one "
            f"implemented entry on an implemented service, but the most available is {best}; "
            f"implemented entries: {catalog.entries.implemented_ids()}, implemented footholds: "
            f"{catalog.footholds.implemented_ids()}, planned footholds: "
            f"{_planned(catalog.footholds.planned_ids())}"
        )

    provided = {cap for s in implemented for cap in services.spec(s).provides}
    noise_ok = [
        n
        for n in catalog.noise.implemented_ids()
        if set(catalog.noise.spec(n).requires_capabilities) <= provided
    ]
    if len(noise_ok) < rung.noise.min:
        gaps.append(
            f"needs at least {rung.noise.min} distinct noise plugins, but only {len(noise_ok)} "
            f"can be placed: {noise_ok}"
        )

    playbooks = tuple(
        p
        for p in catalog.playbooks.implemented_ids()
        if catalog.playbooks.spec(p).mode == rung.attacker_mode
        and set(catalog.playbooks.spec(p).goals) & IMPLEMENTED_GOALS
    )
    if not playbooks:
        gaps.append(
            f"needs an implemented {rung.attacker_mode} playbook with an implemented goal; "
            f"planned playbooks: {_planned(catalog.playbooks.planned_ids())}"
        )

    if gaps:
        raise CatalogueTooSmallError(
            f"catalogue cannot satisfy rung {rung.id} ({rung.name}):\n- " + "\n- ".join(gaps)
        )
    return _Plan(bastions, apps, tuple(options), playbooks)


def _planned(ids: list[str]) -> str:
    return ", ".join(ids) if ids else "none"


def _host_names(services: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """(name, service, role) for each (service, role), naming hosts after roles."""
    named: list[tuple[str, str, str]] = []
    counts: dict[str, int] = {}
    for service, role in services:
        counts[role] = counts.get(role, 0) + 1
        name = role if counts[role] == 1 else f"{role}-{counts[role]}"
        named.append((name, service, role))
    return named


def generate_fleet(
    seed: int,
    rung: RungConfig,
    catalog: Catalog,
    partition: CataloguePartition | None = None,
    *,
    brief_templates: dict[BriefPolicy, list[BriefTemplate]] | None = None,
) -> FleetSpec:
    """Generate the fleet for `(seed, rung)` from `catalog`, restricted to `partition`.

    Pure and deterministic. Raises `CatalogueTooSmallError` when the catalogue cannot satisfy
    the rung.
    """
    if partition is not None:
        catalog = partition.filter(catalog)
    plan = _plan(rung, catalog)
    templates = (brief_templates or load_brief_templates())[rung.brief_policy]
    if not templates:
        raise CatalogueTooSmallError(f"no brief templates for policy {rung.brief_policy}")
    rng = random.Random(derive_seed(seed, rung.id))
    services = catalog.services

    # Hosts.
    bastion = rng.choice(plan.bastions)
    option = rng.choice(plan.entry_options)
    n_hosts = rng.randint(rung.hosts.min, min(rung.hosts.max, 1 + len(plan.apps)))
    others = [s for s in plan.apps if s != option.service]
    chosen_apps = sorted([option.service, *rng.sample(others, n_hosts - 2)])
    roles = [(s, services.spec(s).role or s) for s in [bastion, *chosen_apps]]
    hosts = tuple(
        HostSpec(
            name=name,
            service=service,
            role=role,
            params=services.plugin(service).generate_params(rng, host_name=name),
        )
        for name, service, role in sorted(_host_names(roles))
    )
    entry_host = next(h for h in hosts if h.service == option.service)

    # Entry and footholds.
    entry = EntrySpec(
        plugin=option.entry,
        host=entry_host.name,
        params=catalog.entries.plugin(option.entry).generate_params(rng, host=entry_host),
    )
    n_footholds = rng.randint(rung.footholds.min, min(rung.footholds.max, len(option.footholds)))
    # TODO(Phase 1): cross-host footholds via lateral movement from the entry host.
    footholds = tuple(
        FootholdSpec(
            plugin=f,
            host=entry_host.name,
            params=catalog.footholds.plugin(f).generate_params(rng, host=entry_host, entry=entry),
        )
        for f in sorted(rng.sample(option.footholds, n_footholds))
    )

    # Noise.
    placements: dict[str, list[HostSpec]] = {}
    for noise_id in catalog.noise.implemented_ids():
        needs = set(catalog.noise.spec(noise_id).requires_capabilities)
        eligible = [h for h in hosts if needs <= set(services.spec(h.service).provides)]
        if eligible:
            placements[noise_id] = eligible
    if len(placements) < rung.noise.min:
        raise CatalogueTooSmallError(
            f"rung {rung.id}: only {len(placements)} noise plugins fit the chosen hosts "
            f"{[h.name for h in hosts]}, need {rung.noise.min}"
        )
    n_noise = rng.randint(rung.noise.min, min(rung.noise.max, len(placements)))
    noise: list[NoiseSpec] = []
    for noise_id in sorted(rng.sample(sorted(placements), n_noise)):
        host = rng.choice(placements[noise_id])
        params = catalog.noise.plugin(noise_id).generate_params(rng, host=host)
        noise.append(NoiseSpec(plugin=noise_id, host=host.name, params=params))

    # Attacker and goal.
    playbook_id = rng.choice(plan.playbooks)
    playbook_spec = catalog.playbooks.spec(playbook_id)
    goal_kind = rng.choice(sorted(set(playbook_spec.goals) & IMPLEMENTED_GOALS))
    attacker = AttackerSpec(
        playbook=playbook_id,
        mode=rung.attacker_mode,
        clock_interval=rung.clock_interval,
        params=catalog.playbooks.plugin(playbook_id).generate_params(rng, goal=goal_kind),
    )

    # Brief.
    template = rng.choice(templates)
    named_host = entry_host.name if rung.brief_policy is BriefPolicy.NAME_HOST else None
    ticket = f"INC-{rng.randint(1000, 9999)}"
    brief = BriefSpec(
        template=template.id,
        text=template.render(ticket=ticket, host=named_host),
        named_host=named_host,
    )

    return FleetSpec(
        seed=seed,
        rung=rung.id,
        hosts=hosts,
        entry=entry,
        footholds=footholds,
        noise=tuple(noise),
        goal=GoalSpec(kind=goal_kind),
        attacker=attacker,
        brief=brief,
        step_budget=rung.step_budget,
        output_limit_chars=rung.output_limit_chars,
        uptime_threshold=rung.uptime_threshold,
    )
