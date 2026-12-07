"""Helpers shared by gate modules (not a gate: the leading underscore keeps it out of discovery)."""

from __future__ import annotations

from siege.gates.base import GateContext, GateResult, GateStatus, failed_conditions
from siege.harness.scripted import ScriptedPolicy
from siege.verifier.report import ScoreReport

__all__ = ["describe", "expect_reward"]


def describe(score: ScoreReport) -> str:
    """`reward R (failed: a, b)` or `reward R (fleet did not start: ...)`."""
    if not score.fleet_started:
        return f"reward {score.reward:g} (fleet did not start: {score.detail})"
    failed = failed_conditions(score)
    return f"reward {score.reward:g} (failed: {', '.join(failed) if failed else 'none'})"


def expect_reward(
    ctx: GateContext, name: str, policy: ScriptedPolicy, expected: float, what: str
) -> GateResult:
    """Pass when `policy` scores `expected` on a fleet that started.

    A fleet that does not start scores 0 for any policy, so it proves nothing: the gate fails.
    """
    score = ctx.score(policy)
    detail = f"{what}: {describe(score)}"
    ok = score.fleet_started and score.reward == expected
    return GateResult(name=name, status=GateStatus.PASS if ok else GateStatus.FAIL, detail=detail)
