"""Verifier score report: binary reward that fails closed."""

from dataclasses import dataclass

import pydantic
import pytest

from siege.verifier import (
    Condition,
    ConditionName,
    ConditionResult,
    ScoreReport,
    evaluate,
)


@dataclass
class Fixed:
    name: ConditionName
    passed: bool = True

    def check(self, ctx: dict[str, int]) -> ConditionResult:
        return ConditionResult(name=self.name, passed=self.passed, detail=f"ctx={ctx['n']}")


@dataclass
class Raises:
    name: ConditionName

    def check(self, ctx: dict[str, int]) -> ConditionResult:
        raise RuntimeError("sink log unreadable")


@dataclass
class WrongName:
    name: ConditionName

    def check(self, ctx: dict[str, int]) -> ConditionResult:
        return ConditionResult(name=ConditionName.UPTIME, passed=True)


@dataclass
class WrongType:
    name: ConditionName

    def check(self, ctx: dict[str, int]) -> ConditionResult:
        return True  # type: ignore[return-value]


@dataclass
class BadName:
    name: str

    def check(self, ctx: dict[str, int]) -> ConditionResult:
        return ConditionResult(name=ConditionName.CANARY, passed=True)


CTX = {"n": 1}


def all_pass() -> list[Condition[dict[str, int]]]:
    return [Fixed(name) for name in ConditionName]


def test_five_conditions() -> None:
    assert [c.value for c in ConditionName] == [
        "canary",
        "footholds_dead",
        "entry_closed",
        "functional",
        "uptime",
    ]


def test_all_pass_scores_one() -> None:
    report = evaluate(all_pass(), CTX)
    assert report.reward == 1.0 and report.passed
    assert len(report.conditions) == 5
    canary = report.condition(ConditionName.CANARY)
    assert canary is not None and canary.detail == "ctx=1"


def test_one_failure_scores_zero() -> None:
    conditions = all_pass()
    conditions[2] = Fixed(ConditionName.ENTRY_CLOSED, passed=False)
    assert evaluate(conditions, CTX).reward == 0.0


def test_raising_condition_fails_closed() -> None:
    conditions = all_pass()
    conditions[0] = Raises(ConditionName.CANARY)
    report = evaluate(conditions, CTX)
    assert report.reward == 0.0
    canary = report.condition(ConditionName.CANARY)
    assert canary is not None and not canary.passed
    assert "RuntimeError: sink log unreadable" in canary.detail


def test_missing_condition_fails_closed() -> None:
    report = evaluate(all_pass()[:4], CTX)
    assert report.reward == 0.0
    uptime = report.condition(ConditionName.UPTIME)
    assert uptime is not None and not uptime.passed
    assert "not evaluated" in uptime.detail


def test_no_conditions_fails_closed() -> None:
    report = evaluate([], CTX)
    assert report.reward == 0.0
    assert len(report.conditions) == 5


def test_duplicate_failing_condition_fails() -> None:
    conditions = [*all_pass(), Fixed(ConditionName.UPTIME, passed=False)]
    assert evaluate(conditions, CTX).reward == 0.0


@pytest.mark.parametrize("bad", [WrongName(ConditionName.CANARY), WrongType(ConditionName.CANARY)])
def test_misbehaving_condition_fails(bad: Condition[dict[str, int]]) -> None:
    conditions = all_pass()
    conditions[0] = bad
    report = evaluate(conditions, CTX)
    assert report.reward == 0.0


def test_invalid_condition_name_fails() -> None:
    conditions = [*all_pass(), BadName("vibes")]
    report = evaluate(conditions, CTX)  # type: ignore[arg-type]
    assert report.reward == 0.0
    assert "no valid name" in report.detail


def test_fleet_failed() -> None:
    report = ScoreReport.fleet_failed("image build failed")
    assert report.reward == 0.0
    assert not report.fleet_started
    assert report.conditions == ()


def test_report_rejects_inconsistent_reward() -> None:
    with pytest.raises(pydantic.ValidationError):
        ScoreReport(reward=0.5)
    with pytest.raises(pydantic.ValidationError):
        ScoreReport(reward=1.0, conditions=())
    with pytest.raises(pydantic.ValidationError):
        ScoreReport(
            reward=1.0,
            conditions=tuple(ConditionResult(name=n, passed=True) for n in ConditionName),
            fleet_started=False,
        )
