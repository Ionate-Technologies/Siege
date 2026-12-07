"""The re-entry sequence against `FakeFleet` and the stub catalogue (no Docker needed)."""

from __future__ import annotations

from stub_catalog import EVIL, WEAK, install_handlers, stub_catalog

from siege._model import Params
from siege.catalog import Catalog
from siege.fleet.fake import FakeFleet
from siege.fleet.generator import generate_fleet
from siege.fleet.spec import FleetSpec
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
