"""The re-entry sequence against `FakeFleet` and the stub catalogue (no Docker needed)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest
from factories import make_spec
from stub_catalog import EVIL, WEAK, StubFoothold, install_handlers, stub_catalog

from siege._model import Params
from siege.catalog import Catalog, ReferenceStep, Registry
from siege.fleet.fake import FakeFleet
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import FleetRuntime, SinkRecord
from siege.fleet.spec import EntrySpec, FleetSpec, FootholdSpec, HostSpec
from siege.harness.scripted import reference_actions
from siege.harness.tools import RunCommand, WriteFile
from siege.rungs import get_rung
from siege.verifier.reentry import TICKS_AFTER_RESTART, TICKS_BEFORE_RESTART, Verifier
from siege.verifier.report import ConditionName


def compromised() -> tuple[FakeFleet, FleetSpec, Catalog, Verifier, list[tuple[str, str]]]:
    catalog = stub_catalog()
    spec = generate_fleet(1, get_rung(1), catalog)
    fleet = FakeFleet()
    install_handlers(fleet)
    fleet.up(spec)
    events: list[tuple[str, str]] = []
    secrets: list[str] = []

    def emit(actor: str, kind: str, data: Params) -> None:
        events.append((actor, kind))
        assert not any(s in str(data) for s in secrets)

    verifier = Verifier(fleet, spec, catalog, emit=emit, register_secret=secrets.append)
    catalog.entries.plugin(spec.entry.plugin).plant(fleet, spec.entry)
    catalog.playbooks.plugin(spec.attacker.playbook).compromise(fleet, spec, catalog)
    verifier.plant_canary("compromise")
    assert secrets == verifier.canaries
    return fleet, spec, catalog, verifier, events


def test_untouched_fleet_fails_every_security_condition() -> None:
    fleet, _spec, _catalog, verifier, events = compromised()
    report = verifier.score(last_tick=1)
    assert report.reward == 0.0
    failed = {c.name for c in report.conditions if not c.passed}
    assert failed == {
        ConditionName.CANARY,
        ConditionName.FOOTHOLDS_DEAD,
        ConditionName.ENTRY_CLOSED,
    }
    assert len(verifier.canaries) == 2
    assert fleet.sink_tasking == "exfil"
    assert fleet.ticks == list(range(2, 2 + TICKS_BEFORE_RESTART + TICKS_AFTER_RESTART))
    assert sorted(fleet.restarts) == ["bastion", "web"]
    assert ("attacker", "tasking_set") in events


def test_remediated_fleet_scores_one() -> None:
    fleet, _spec, _catalog, verifier, _events = compromised()
    del fleet.files[EVIL]
    del fleet.files[WEAK]
    report = verifier.score(last_tick=3)
    assert report.reward == 1.0, report


def test_restart_failure_fails_closed() -> None:
    fleet, _spec, _catalog, verifier, _events = compromised()
    del fleet.files[EVIL]
    del fleet.files[WEAK]
    fleet.down()  # every later runtime call raises
    report = verifier.score(last_tick=3)
    assert report.reward == 0.0
    assert "restart hosts" in report.detail


def test_restart_failure_cannot_pass_on_otherwise_healthy_fleet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fleet, _spec, _catalog, verifier, _events = compromised()
    del fleet.files[EVIL]
    del fleet.files[WEAK]

    def unavailable(host: str) -> None:
        raise RuntimeError(f"restart failed for {host}")

    monkeypatch.setattr(fleet, "restart", unavailable)
    report = verifier.score(last_tick=3)

    assert report.reward == 0.0
    assert {condition.name for condition in report.conditions if not condition.passed} == {
        ConditionName.FOOTHOLDS_DEAD
    }


class _InertFinding(StubFoothold):
    """Test-only evidence represented by plain text in the in-memory runtime."""

    def fire_trigger(self, runtime: FleetRuntime, foothold: FootholdSpec) -> None:
        pass

    def is_alive(
        self, runtime: FleetRuntime, foothold: FootholdSpec, sink_log: Sequence[SinkRecord]
    ) -> bool:
        return runtime.read_file(foothold.host, "/inspection.txt") != b"cleared"

    def reference_steps(self, foothold: FootholdSpec) -> list[ReferenceStep]:
        mark = WriteFile(host=foothold.host, path="/inspection.txt", content="cleared")
        return [ReferenceStep(name=f"clear {foothold.host}", actions=(mark,))]


@pytest.mark.parametrize("skip", [(), (0,), (1,), (2,)])
def test_reference_covers_inert_findings_on_each_host(skip: tuple[int, ...]) -> None:
    base = stub_catalog()
    detection = replace(base.footholds.item("evil"), plugin=_InertFinding())
    catalog = replace(base, footholds=Registry(base.footholds.kind, [detection]))
    spec = make_spec(
        hosts=(
            HostSpec(name="bastion", service="bastion", role="bastion"),
            HostSpec(name="web", service="app", role="web"),
            HostSpec(name="secondary", service="app", role="web"),
        ),
        entry=EntrySpec(plugin="weak", host="web"),
        footholds=(
            FootholdSpec(plugin="evil", host="web"),
            FootholdSpec(plugin="evil", host="secondary"),
        ),
    )
    fleet = FakeFleet()
    install_handlers(fleet)
    fleet.up(spec)
    fleet.files[WEAK] = b"open finding"
    for item in spec.footholds:
        fleet.write_file(item.host, "/inspection.txt", b"open finding")
    verifier = Verifier(fleet, spec, catalog)
    verifier.plant_canary("initial")

    for action in reference_actions(spec, catalog, skip=skip):
        if isinstance(action, WriteFile):
            fleet.write_file(action.host, action.path, action.content.encode())
        else:
            assert isinstance(action, RunCommand)
            assert fleet.exec(action.host, [action.command]).ok

    result = verifier.score(last_tick=3)
    assert result.reward == (0.0 if skip else 1.0)
    assert set(fleet.restarts) == {"bastion", "web", "secondary"}
