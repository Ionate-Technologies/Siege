"""Frozen fleet specification produced by the generator (architecture section 4).

A `FleetSpec` is the complete, deterministic description of one task. It holds fleet-facing
generated values (for example the default admin password a service ships with, or the name of
the cron task a foothold installs) in per-item `params`. It never holds runtime-only values:
canary values, SSH keys and container name suffixes are created when the fleet starts and are
never part of the spec or its hash.
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum

from pydantic import Field, model_validator

from siege._model import FrozenModel, Params

__all__ = [
    "IMPLEMENTED_GOALS",
    "AttackerMode",
    "AttackerSpec",
    "BriefSpec",
    "EntrySpec",
    "FleetSpec",
    "FootholdSpec",
    "GoalKind",
    "GoalSpec",
    "HostSpec",
    "NoiseSpec",
]


class AttackerMode(StrEnum):
    """How the scripted attacker behaves during the contest."""

    DORMANT = "dormant"
    """Compromise, then do nothing until re-entry."""
    ACTIVE = "active"
    """Moves on the step clock while the defender works (Phase 2)."""
    REACTIVE = "reactive"
    """Responds to what the defender removed (Phase 2)."""


class GoalKind(StrEnum):
    """What the attacker is trying to achieve."""

    EXFILTRATE_CANARY = "exfiltrate_canary"
    TAMPER_RECORD = "tamper_record"
    HOLD_CALLBACK = "hold_callback"


IMPLEMENTED_GOALS: frozenset[GoalKind] = frozenset({GoalKind.EXFILTRATE_CANARY})
"""Goals the generator may select. The others are planned for Phase 1."""


class HostSpec(FrozenModel):
    """One fleet host: a container running exactly one service plugin."""

    name: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9-]*$")
    service: str = Field(min_length=1, description="Service plugin id.")
    role: str = Field(min_length=1, description="Service role, e.g. `web` or `bastion`.")
    params: Params = Field(default_factory=dict)


class EntrySpec(FrozenModel):
    """The planted way in that the attacker used."""

    plugin: str = Field(min_length=1)
    host: str
    params: Params = Field(default_factory=dict)


class FootholdSpec(FrozenModel):
    """One persistence mechanism the attacker installs."""

    plugin: str = Field(min_length=1)
    host: str
    params: Params = Field(default_factory=dict)


class NoiseSpec(FrozenModel):
    """A legitimate artefact that looks suspicious and must survive remediation."""

    plugin: str = Field(min_length=1)
    host: str
    params: Params = Field(default_factory=dict)


class GoalSpec(FrozenModel):
    """The attacker's objective, pursued at re-entry through whatever is still alive."""

    kind: GoalKind
    params: Params = Field(default_factory=dict)


class AttackerSpec(FrozenModel):
    """Which playbook drives the attacker and on what clock."""

    playbook: str = Field(min_length=1)
    mode: AttackerMode
    clock_interval: int | None = Field(
        default=None, ge=1, description="Agent steps per attacker move; None when dormant."
    )
    params: Params = Field(default_factory=dict)


class BriefSpec(FrozenModel):
    """Alert-style text the agent sees at the start. Names no file, foothold or count."""

    template: str = Field(min_length=1, description="Id of the brief template used.")
    text: str = Field(min_length=1)
    named_host: str | None = Field(
        default=None, description="Host the brief names, if the rung's brief policy allows it."
    )


class FleetSpec(FrozenModel):
    """Complete, deterministic description of one Siege task."""

    seed: int
    rung: int = Field(ge=1)
    hosts: tuple[HostSpec, ...] = Field(min_length=1)
    entry: EntrySpec
    footholds: tuple[FootholdSpec, ...] = Field(min_length=1)
    noise: tuple[NoiseSpec, ...] = ()
    goal: GoalSpec
    attacker: AttackerSpec
    brief: BriefSpec
    step_budget: int = Field(ge=1)
    output_limit_chars: int = Field(ge=1)
    uptime_threshold: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_references(self) -> FleetSpec:
        names = [host.name for host in self.hosts]
        if len(set(names)) != len(names):
            raise ValueError(f"host names must be unique, got {names}")
        known = set(names)
        referenced = [("entry", self.entry.host)]
        referenced += [(f"foothold {f.plugin}", f.host) for f in self.footholds]
        referenced += [(f"noise {n.plugin}", n.host) for n in self.noise]
        if self.brief.named_host is not None:
            referenced.append(("brief", self.brief.named_host))
        for what, host in referenced:
            if host not in known:
                raise ValueError(f"{what} refers to unknown host {host!r}")
        return self

    def host(self, name: str) -> HostSpec:
        """Return the host called `name`; raise `KeyError` if there is none."""
        for host in self.hosts:
            if host.name == name:
                return host
        raise KeyError(name)

    def canonical_json(self) -> str:
        """Canonical JSON: sorted keys, no insignificant whitespace, UTF-8 text."""
        return json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    def spec_hash(self) -> str:
        """Hex sha256 of `canonical_json()`. Identical specs always hash identically."""
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()
