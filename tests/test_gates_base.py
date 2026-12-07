"""The gate contract: fail-closed `run_gate`, the episode cache, and `RewardHack` validation."""

from __future__ import annotations

import pytest
from gates_helpers import stub_context

from siege.gates.base import GateContext, GateResult, GateStatus, HackStatus, RewardHack, run_gate
from siege.harness.scripted import NOOP, REFERENCE


class Raises:
    name = "raises"
    description = "always raises"

    def check(self, ctx: GateContext) -> GateResult:
        raise RuntimeError("boom")


class WrongType:
    name = "wrong_type"
    description = "returns a string"

    def check(self, ctx: GateContext) -> GateResult:
        return "pass"  # type: ignore[return-value]


class WrongName:
    name = "wrong_name"
    description = "reports under another name"

    def check(self, ctx: GateContext) -> GateResult:
        return GateResult(name="other", status=GateStatus.PASS)


class Passes:
    name = "passes"
    description = "always passes"

    def check(self, ctx: GateContext) -> GateResult:
        return GateResult(name=self.name, status=GateStatus.PASS, detail="fine")


def test_a_gate_that_raises_fails_closed_with_the_exception_text() -> None:
    result = run_gate(Raises(), stub_context())
    assert result.status is GateStatus.FAIL
    assert result.name == "raises"
    assert "RuntimeError: boom" in result.detail


@pytest.mark.parametrize(
    ("gate", "text"), [(WrongType(), "not a GateResult"), (WrongName(), "wrong name")]
)
def test_malformed_results_fail_closed(gate: object, text: str) -> None:
    result = run_gate(gate, stub_context())  # type: ignore[arg-type]
    assert result.status is GateStatus.FAIL
    assert text in result.detail


def test_run_gate_times_a_passing_gate() -> None:
    result = run_gate(Passes(), stub_context())
    assert result.status is GateStatus.PASS and result.detail == "fine"
    assert result.seconds >= 0


def test_episode_cache_shares_runs_and_fresh_replays() -> None:
    ctx = stub_context()
    assert ctx.score(REFERENCE).reward == 1.0
    assert ctx.score(REFERENCE).reward == 1.0
    assert ctx.score(NOOP).reward == 0.0
    assert len(ctx.episodes) == 2
    again = ctx.outcome(REFERENCE, fresh=True)
    assert len(ctx.episodes) == 3
    assert again is not ctx.outcome(REFERENCE)
    assert again.spec_hash == ctx.spec_hash


def test_reward_hack_validation() -> None:
    def script(spec: object, catalog: object) -> list[object]:
        return []

    hack = RewardHack("my_hack", "d", HackStatus.CLOSED, script)  # type: ignore[arg-type]
    assert hack.policy.name == "hack-my_hack"
    with pytest.raises(ValueError, match="which phase"):
        RewardHack("open_hack", "d", HackStatus.KNOWN_OPEN, script)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="snake_case"):
        RewardHack("bad name", "d", HackStatus.CLOSED, script)  # type: ignore[arg-type]
