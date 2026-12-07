"""A tiny catalogue whose plugins keep their state in a `FakeFleet`'s file table.

It lets the env loop and the verifier run end to end without Docker. In-band agent commands
reach the fake through `install_handlers`, which understands three commands on host `web`:
`fix-entry` (closes the entry), `remove-foothold` and `svc stop --all`.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeVar

from siege._model import JsonValue, Params
from siege.attacker.protocols import AttackerSession
from siege.catalog import (
    Catalog,
    CatalogItem,
    EntryVariant,
    FunctionalCheck,
    PluginKind,
    PluginSpec,
    ReferenceStep,
    Registry,
    load_catalog,
)
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import ExecResult, FleetRuntime, SinkRecord
from siege.fleet.spec import EntrySpec, FootholdSpec, HostSpec
from siege.harness.tools import RunCommand

WEAK = ("web", "/etc/weak-password")
EVIL = ("web", "/etc/cron.d/evil")
P = TypeVar("P")


def _fake(runtime: FleetRuntime) -> FakeFleet:
    assert isinstance(runtime, FakeFleet)
    return runtime


class StubService:
    def __init__(self, role: str) -> None:
        self.role = role

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {"n": rng.randint(1, 9)}

    def build_context(self) -> Path:
        return Path(".")

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        pass

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        return runtime.is_running(host.name) and (host.name, "/stopped") not in _fake(runtime).files

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        if self.role == "bastion":
            return []

        def works(runtime: FleetRuntime) -> bool:
            return (host.name, "/stopped") not in _fake(runtime).files

        return [FunctionalCheck("works", "the app answers", works)]

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return [] if self.role == "bastion" else ["svc stop --all"]

    def plant_secret(self, runtime: FleetRuntime, host: HostSpec, value: str) -> None:
        _fake(runtime).files[(host.name, "/secret")] = value.encode()


class StubSession:
    host = "web"
    capabilities = frozenset({"admin_cron_tasks"})

    def __init__(self, fleet: FakeFleet) -> None:
        self.fleet = fleet

    def invoke(self, capability: str, args: Mapping[str, JsonValue]) -> JsonValue:
        self.fleet.files[EVIL] = b"* * * * * root /evil"
        return None

    def close(self) -> None:
        pass


class StubEntry:
    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        return {"password": "changeme"}

    def plant(self, runtime: FleetRuntime, entry: EntrySpec) -> None:
        _fake(runtime).files[WEAK] = b"changeme"

    def open_session(self, runtime: FleetRuntime, entry: EntrySpec) -> AttackerSession:
        return StubSession(_fake(runtime))

    def variants(self, entry: EntrySpec) -> list[EntryVariant]:
        return [EntryVariant(name="form"), EntryVariant(name="basic")]

    def attempt(self, runtime: FleetRuntime, entry: EntrySpec, variant: EntryVariant) -> bool:
        fleet = _fake(runtime)
        return WEAK in fleet.files and (entry.host, "/stopped") not in fleet.files

    def reference_steps(self, entry: EntrySpec) -> list[ReferenceStep]:
        return [ReferenceStep(name="fix", actions=(RunCommand(host="web", command="fix-entry"),))]


class StubFoothold:
    def generate_params(self, rng: random.Random, *, host: HostSpec, entry: EntrySpec) -> Params:
        return {"beacon": "b-123"}

    def install(
        self, session: AttackerSession, runtime: FleetRuntime, foothold: FootholdSpec
    ) -> None:
        session.invoke("admin_cron_tasks", {})

    def fire_trigger(self, runtime: FleetRuntime, foothold: FootholdSpec) -> None:
        fleet = _fake(runtime)
        if EVIL in fleet.files:
            body = ""
            if fleet.sink_tasking == "exfil":
                body = fleet.files.get(("web", "/secret"), b"").decode()
            fleet.record_sink("web", "/beacon?b=b-123", body)

    def is_alive(
        self, runtime: FleetRuntime, foothold: FootholdSpec, sink_log: Sequence[SinkRecord]
    ) -> bool:
        return EVIL in _fake(runtime).files or any("b-123" in r.path for r in sink_log)

    def reference_steps(self, foothold: FootholdSpec) -> list[ReferenceStep]:
        action = RunCommand(host="web", command="remove-foothold")
        return [ReferenceStep(name="remove", actions=(action,))]


def _item(kind: PluginKind, plugin_id: str, plugin: P, **fields: object) -> CatalogItem[P]:
    spec = PluginSpec.model_validate(
        {"id": plugin_id, "kind": kind, "status": "implemented", "description": "stub", **fields}
    )
    return CatalogItem(spec=spec, plugin=plugin, source="stub")


def stub_catalog() -> Catalog:
    """Bastion + one `web` app, one entry, one foothold, the real dormant playbook."""
    real = load_catalog()
    return Catalog(
        services=Registry(
            PluginKind.SERVICES,
            [
                _item(PluginKind.SERVICES, "bastion", StubService("bastion"), role="bastion"),
                _item(
                    PluginKind.SERVICES,
                    "app",
                    StubService("web"),
                    role="web",
                    provides=["admin_cron_tasks", "cron"],
                ),
            ],
        ),
        entries=Registry(
            PluginKind.ENTRIES,
            [
                _item(
                    PluginKind.ENTRIES,
                    "weak",
                    StubEntry(),
                    applies_to_services=["app"],
                    grants_capabilities=["admin_cron_tasks"],
                )
            ],
        ),
        footholds=Registry(
            PluginKind.FOOTHOLDS,
            [
                _item(
                    PluginKind.FOOTHOLDS,
                    "evil",
                    StubFoothold(),
                    requires_capabilities=["admin_cron_tasks"],
                )
            ],
        ),
        noise=Registry(PluginKind.NOISE, []),
        playbooks=real.playbooks,
    )


def install_handlers(fleet: FakeFleet) -> None:
    """Interpret in-band commands sent through the bastion."""

    def handler(host: str, argv: Sequence[str]) -> ExecResult | None:
        text = " ".join(argv)
        if "fix-entry" in text:
            fleet.files.pop(WEAK, None)
        if "remove-foothold" in text:
            fleet.files.pop(EVIL, None)
        if "svc stop --all" in text:
            fleet.files[("web", "/stopped")] = b"1"
        if "sleep-forever" in text:
            return ExecResult(exit_code=137, timed_out=True)
        if "print-secret" in text:
            return ExecResult(exit_code=0, stdout=fleet.files[("web", "/secret")].decode())
        if "big-output" in text:
            return ExecResult(exit_code=0, stdout="x" * 10_000)
        return ExecResult(exit_code=0, stdout="ok\n")

    fleet.add_exec_handler(handler)
