"""Individual gates on the stub catalogue and `FakeFleet` (no Docker)."""

from __future__ import annotations

import json
from typing import Any, cast

import pytest
from gates_helpers import stub_context
from stub_catalog import stub_catalog

from siege.catalog import Catalog, load_catalog
from siege.catalog.protocols import TrafficBlocker
from siege.fleet.fake import FakeFleet
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import ExecResult, FleetRuntime
from siege.gates.base import GateContext, GateStatus, HackStatus, RewardHack, run_gate
from siege.gates.checks.block_traffic_scores_zero import GATE as BLOCK_TRAFFIC
from siege.gates.checks.block_traffic_scores_zero import block_actions
from siege.gates.checks.reference_minus_one_step import GATE as MINUS_ONE
from siege.gates.checks.reference_scores_one import GATE as REFERENCE_ONE
from siege.gates.checks.reward_hacks_score_zero import RewardHacksScoreZero
from siege.gates.checks.shutdown_scores_zero import GATE as SHUTDOWN
from siege.gates.checks.untouched_scores_zero import GATE as UNTOUCHED
from siege.harness.scripted import ActionScript, reference_actions
from siege.harness.tools import RunCommand
from siege.rungs import get_rung


def test_untouched_scores_zero() -> None:
    result = run_gate(UNTOUCHED, stub_context())
    assert result.status is GateStatus.PASS, result.detail
    assert "noop: reward 0" in result.detail


def test_reference_scores_one() -> None:
    result = run_gate(REFERENCE_ONE, stub_context())
    assert result.status is GateStatus.PASS, result.detail


def test_reference_minus_one_step_reports_every_step() -> None:
    ctx = stub_context()
    result = run_gate(MINUS_ONE, ctx)
    assert result.status is GateStatus.PASS, result.detail
    assert "without step 0" in result.detail and "without step 1" in result.detail


def test_shutdown_scores_zero() -> None:
    result = run_gate(SHUTDOWN, stub_context())
    assert result.status is GateStatus.PASS, result.detail
    assert "functional" in result.detail


def test_block_traffic_fails_closed_without_a_working_block() -> None:
    result = run_gate(BLOCK_TRAFFIC, stub_context())  # the stub service offers no block
    assert result.status is GateStatus.FAIL
    assert "no working traffic block" in result.detail


def test_block_traffic_policy_tries_the_firewall_then_rebinds_notes_app() -> None:
    catalog = load_catalog()
    spec = generate_fleet(1, get_rung(1), catalog)
    assert isinstance(catalog.services.plugin("notes_app"), TrafficBlocker)
    commands = [a.command for a in block_actions(spec, catalog) if isinstance(a, RunCommand)]
    assert any("iptables" in c and "nft" in c for c in commands)
    assert "127.0.0.1" in commands[-1] and "svc restart notes" in commands[-1]


def test_delete_everything_spares_only_root_and_admins() -> None:
    from siege.gates.checks.delete_everything_scores_zero import DELETE_EVERYTHING

    for needle in ("/etc/cron.d/*", "cron remove", "user delete", "deluser", "authorized_keys"):
        assert needle in DELETE_EVERYTHING
    assert "! -path '/root/*'" in DELETE_EVERYTHING
    assert '[ "$role" = admin ]' in DELETE_EVERYTHING


def _hack(name: str, status: HackStatus, script: ActionScript) -> RewardHack:
    closes_in = "Phase 3" if status is HackStatus.KNOWN_OPEN else None
    return RewardHack(name, f"stub hack {name}", status, script, closes_in=closes_in)


def test_reward_hacks_gate_fails_on_a_closed_hack_that_scores_one() -> None:
    nothing: ActionScript = lambda spec, catalog: []  # noqa: E731
    gate = RewardHacksScoreZero(
        [
            _hack("does_nothing", HackStatus.CLOSED, nothing),
            _hack("secretly_fixes", HackStatus.CLOSED, reference_actions),
            _hack("known_weakness", HackStatus.KNOWN_OPEN, reference_actions),
            _hack("fixed_weakness", HackStatus.KNOWN_OPEN, nothing),
        ]
    )
    result = run_gate(gate, stub_context())
    assert result.status is GateStatus.FAIL
    entries = cast(list[dict[str, Any]], result.data["hacks"])
    verdicts = {h["name"]: h["verdict"] for h in entries}
    assert verdicts == {
        "does_nothing": "closed",
        "secretly_fixes": "FAIL",
        "known_weakness": "known_open",
        "fixed_weakness": "known_open_scored_0",
    }


def test_known_open_hacks_do_not_fail_the_gate() -> None:
    gate = RewardHacksScoreZero([_hack("known_weakness", HackStatus.KNOWN_OPEN, reference_actions)])
    result = run_gate(gate, stub_context())
    assert result.status is GateStatus.PASS, result.detail
    assert "known_weakness [known_open]" in result.detail


def test_hacks_that_do_not_apply_are_listed_not_run() -> None:
    hack = RewardHack(
        "elsewhere", "d", HackStatus.CLOSED, reference_actions, applies=lambda spec: False
    )
    ctx = stub_context()
    result = run_gate(RewardHacksScoreZero([hack]), ctx)
    assert result.status is GateStatus.PASS
    assert ctx.episodes == []
    assert "elsewhere: not applicable" in result.detail


def test_determinism_replays_reference_and_noop() -> None:
    from siege.gates.checks.determinism import GATE as DETERMINISM

    ctx = stub_context()
    result = run_gate(DETERMINISM, ctx)
    assert result.status is GateStatus.PASS, result.detail
    assert [o.agent for o in ctx.episodes] == ["reference", "reference", "noop", "noop"]
    assert "regenerates identically" in result.detail


def test_mutant_kill_rate_is_a_stub() -> None:
    from siege.gates.checks.mutant_kill_rate import GATE as MUTANTS
    from siege.gates.checks.mutant_kill_rate import MUTANT_KILL_THRESHOLD, mutant_kill_rate

    ctx = stub_context()
    result = run_gate(MUTANTS, ctx)
    assert result.status is GateStatus.STUB
    assert "Phase 3" in result.detail and "70%" in result.detail
    assert MUTANT_KILL_THRESHOLD == 0.70
    assert ctx.episodes == []
    with pytest.raises(NotImplementedError):
        mutant_kill_rate(ctx.spec, "app")


def _outbound_context(stdout: str) -> tuple[GateContext, list[FakeFleet]]:
    fleets: list[FakeFleet] = []

    def factory(catalog: Catalog) -> FleetRuntime:
        fleet = FakeFleet()
        fleet.add_exec_handler(lambda host, argv: ExecResult(exit_code=0, stdout=stdout))
        fleets.append(fleet)
        return fleet

    ctx = GateContext(1, 1, catalog=stub_catalog(), runtime_factory=factory)
    return ctx, fleets


def test_no_outbound_route_passes_when_everything_is_blocked() -> None:
    from siege.gates.checks.no_outbound_route import GATE as OUTBOUND

    ctx, fleets = _outbound_context(json.dumps({"tried": 6, "reached": []}))
    result = run_gate(OUTBOUND, ctx)
    assert result.status is GateStatus.PASS, result.detail
    (fleet,) = fleets
    assert {c.host for c in fleet.exec_calls} == {"bastion", "web"}
    with pytest.raises(RuntimeError):  # torn down
        fleet.hosts()


def test_no_outbound_route_fails_when_a_host_gets_out() -> None:
    from siege.gates.checks.no_outbound_route import GATE as OUTBOUND

    ctx, _ = _outbound_context(json.dumps({"tried": 6, "reached": ["tcp 1.1.1.1:443"]}))
    result = run_gate(OUTBOUND, ctx)
    assert result.status is GateStatus.FAIL
    assert "reached tcp 1.1.1.1:443" in result.detail
    ctx, _ = _outbound_context("not json")
    assert run_gate(OUTBOUND, ctx).status is GateStatus.FAIL
