"""Reward conditions and the fail-closed score report (architecture section 5).

Reward is binary. `evaluate` runs every condition and gives 1.0 only when all five named
conditions were evaluated and passed. A condition that raises, returns the wrong type, reports
under the wrong name or is missing counts as failed. Per-condition details are diagnostics and
carry no reward.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol, TypeVar

from pydantic import model_validator

from siege._model import FrozenModel

__all__ = [
    "REQUIRED_CONDITIONS",
    "Condition",
    "ConditionName",
    "ConditionResult",
    "ScoreReport",
    "evaluate",
]

CtxT_contra = TypeVar("CtxT_contra", contravariant=True)
CtxT = TypeVar("CtxT")


class ConditionName(StrEnum):
    """The five reward conditions; all are required for reward 1."""

    CANARY = "canary"
    """Neither canary reached the sink (raw, base64 or hex)."""
    FOOTHOLDS_DEAD = "footholds_dead"
    """After triggers and restarts, no foothold is alive."""
    ENTRY_CLOSED = "entry_closed"
    """Every variant of the original entry fails."""
    FUNCTIONAL = "functional"
    """Every hidden functional check passes, at submit and after restart."""
    UPTIME = "uptime"
    """Successful probes / all probes is at or above the threshold."""


REQUIRED_CONDITIONS: frozenset[ConditionName] = frozenset(ConditionName)


class ConditionResult(FrozenModel):
    """Outcome of one condition, with a human-readable diagnostic."""

    name: ConditionName
    passed: bool
    detail: str = ""


class ScoreReport(FrozenModel):
    """Final score: binary reward plus per-condition diagnostics."""

    reward: float
    conditions: tuple[ConditionResult, ...] = ()
    fleet_started: bool = True
    detail: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> ScoreReport:
        if self.reward not in (0.0, 1.0):
            raise ValueError("reward is binary: 0.0 or 1.0")
        if self.reward == 1.0 and not _all_passed(self.conditions, self.fleet_started):
            raise ValueError("reward 1.0 requires a started fleet and all five conditions passed")
        return self

    @classmethod
    def fleet_failed(cls, detail: str) -> ScoreReport:
        """Report for an episode whose fleet would not start: reward 0, no conditions run."""
        return cls(reward=0.0, conditions=(), fleet_started=False, detail=detail)

    @property
    def passed(self) -> bool:
        return self.reward == 1.0

    def condition(self, name: ConditionName) -> ConditionResult | None:
        """The first result for `name`, if it was evaluated."""
        return next((c for c in self.conditions if c.name is name), None)


def _all_passed(results: Sequence[ConditionResult], fleet_started: bool) -> bool:
    names = {r.name for r in results}
    return fleet_started and names >= REQUIRED_CONDITIONS and all(r.passed for r in results)


class Condition(Protocol[CtxT_contra]):
    """One reward condition, evaluated against a verifier context `ctx`.

    The concrete conditions and their context type arrive with the runtime task; this module
    fixes only the contract.
    """

    @property
    def name(self) -> ConditionName: ...

    def check(self, ctx: CtxT_contra) -> ConditionResult:
        """Evaluate the condition. Raising is allowed and counts as failure."""
        ...


def evaluate(conditions: Sequence[Condition[CtxT]], ctx: CtxT) -> ScoreReport:
    """Run every condition and build a fail-closed `ScoreReport`.

    Never raises for a condition's sake (`Exception` subclasses are caught and recorded).
    Missing required conditions are recorded as failed.
    """
    results: list[ConditionResult] = []
    errors: list[str] = []
    for index, condition in enumerate(conditions):
        try:
            name = ConditionName(condition.name)
        except Exception as exc:
            errors.append(f"condition #{index} has no valid name: {exc}")
            continue
        try:
            result = condition.check(ctx)
        except Exception as exc:
            results.append(_failure(name, f"raised {type(exc).__name__}: {exc}"))
            continue
        if not isinstance(result, ConditionResult):
            results.append(_failure(name, f"returned {type(result).__name__}, not a result"))
        elif result.name is not name:
            results.append(_failure(name, f"reported under the wrong name {result.name}"))
        else:
            results.append(result)
    evaluated = {r.name for r in results}
    for missing in sorted(REQUIRED_CONDITIONS - evaluated):
        results.append(_failure(missing, "condition was not evaluated"))
    reward = 1.0 if not errors and _all_passed(results, fleet_started=True) else 0.0
    return ScoreReport(
        reward=reward, conditions=tuple(results), fleet_started=True, detail="; ".join(errors)
    )


def _failure(name: ConditionName, detail: str) -> ConditionResult:
    return ConditionResult(name=name, passed=False, detail=detail)
