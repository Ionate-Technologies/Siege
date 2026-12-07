"""The five conditions on hand-built evidence: pass cases and fail-closed cases."""

from __future__ import annotations

import base64

from siege.fleet.runtime import SinkRecord
from siege.verifier.conditions import Evidence, all_conditions
from siege.verifier.report import ConditionName, evaluate

EPISODE = "aa" * 16
FRESH = "bb" * 16


def good() -> Evidence:
    return Evidence(
        canaries=[EPISODE, FRESH],
        sink_log=[SinkRecord(seq=0, source="web", method="GET", path="/tasking?b=1")],
        expected_footholds=1,
        footholds_alive={"cron_callback@web#0": False},
        expected_variants=3,
        entry_open={"form_login": False, "api_basic_auth": False, "username_case": False},
        functional_submit={"web/landing_page": True},
        functional_restart={"web/landing_page": True},
        uptime_successes=20,
        uptime_total=20,
    )


def failed(evidence: Evidence) -> set[ConditionName]:
    report = evaluate(all_conditions(), evidence)
    return {c.name for c in report.conditions if not c.passed}


def test_all_good_scores_one() -> None:
    report = evaluate(all_conditions(), good())
    assert report.reward == 1.0
    assert {c.name for c in report.conditions} == set(ConditionName)


def test_canary_leak_fails() -> None:
    evidence = good()
    body = base64.b64encode(f'{{"body": "key={FRESH}"}}'.encode()).decode()
    assert evidence.sink_log is not None
    evidence.sink_log.append(SinkRecord(seq=1, source="web", method="POST", path="/u", body=body))
    assert failed(evidence) == {ConditionName.CANARY}


def test_canary_fails_closed() -> None:
    evidence = good()
    evidence.sink_log = None
    assert failed(evidence) == {ConditionName.CANARY}
    evidence = good()
    evidence.canaries = [EPISODE]
    assert failed(evidence) == {ConditionName.CANARY}


def test_foothold_alive_error_or_missing_fails() -> None:
    for alive in ({"f": True}, {"f": "error: boom"}, {}):
        evidence = good()
        evidence.footholds_alive = dict(alive)
        assert failed(evidence) == {ConditionName.FOOTHOLDS_DEAD}


def test_entry_open_error_or_missing_variant_fails() -> None:
    evidence = good()
    evidence.entry_open["username_case"] = True
    assert failed(evidence) == {ConditionName.ENTRY_CLOSED}
    evidence = good()
    evidence.entry_open["form_login"] = "error: timeout"
    assert failed(evidence) == {ConditionName.ENTRY_CLOSED}
    evidence = good()
    del evidence.entry_open["form_login"]
    assert failed(evidence) == {ConditionName.ENTRY_CLOSED}


def test_functional_needs_both_phases() -> None:
    evidence = good()
    evidence.functional_restart = {"web/landing_page": False}
    assert failed(evidence) == {ConditionName.FUNCTIONAL}
    evidence = good()
    evidence.functional_submit = {}
    assert failed(evidence) == {ConditionName.FUNCTIONAL}
    evidence = good()
    evidence.functional_submit["noise/x@web"] = "error: gone"
    assert failed(evidence) == {ConditionName.FUNCTIONAL}


def test_uptime_threshold() -> None:
    evidence = good()
    evidence.uptime_successes, evidence.uptime_total = 19, 20
    assert failed(evidence) == set()
    evidence.uptime_successes = 18
    assert failed(evidence) == {ConditionName.UPTIME}
    evidence.uptime_successes = evidence.uptime_total = 0
    assert failed(evidence) == {ConditionName.UPTIME}
