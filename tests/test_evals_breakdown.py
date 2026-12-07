"""Tests for grouped breakdowns and condition pass rates."""

import pytest

from siege.evals.breakdown import breakdown_by, condition_pass_rates
from siege.evals.records import EpisodeResult
from siege.evals.stats import wilson_interval


def ep(
    task_id: str,
    reward: float,
    rung: int = 1,
    split: str = "val",
    tier: str | None = None,
    model: str = "m",
    conditions: dict[str, bool] | None = None,
) -> EpisodeResult:
    return EpisodeResult.model_validate(
        {
            "task_id": task_id,
            "seed": 0,
            "rung": rung,
            "split": split,
            "tier": tier,
            "model": model,
            "reward": reward,
            "conditions": conditions or {},
        }
    )


def test_breakdown_by_rung_sorted_numerically() -> None:
    results = [ep("a", 1.0, rung=10), ep("b", 0.0, rung=2), ep("c", 1.0, rung=2)]
    rows = breakdown_by(results, "rung")
    assert [r.key for r in rows] == ["2", "10"]
    two = rows[0]
    assert (two.group, two.n, two.successes, two.pass_at_1) == ("rung", 2, 1, 0.5)
    assert (two.ci_low, two.ci_high) == wilson_interval(1, 2)


def test_breakdown_by_tier_handles_none() -> None:
    results = [ep("a", 1.0, tier="T1"), ep("b", 0.0), ep("c", 1.0, tier="T1")]
    rows = {r.key: r for r in breakdown_by(results, "tier")}
    assert rows["T1"].n == 2 and rows["T1"].successes == 2
    assert rows["none"].n == 1 and rows["none"].successes == 0


def test_breakdown_by_split_and_model() -> None:
    results = [
        ep("a", 1.0, split="train", model="x"),
        ep("b", 0.0, split="val", model="y"),
        ep("c", 1.0, split="val", model="x"),
    ]
    assert {r.key: r.n for r in breakdown_by(results, "split")} == {"train": 1, "val": 2}
    assert {r.key: r.successes for r in breakdown_by(results, "model")} == {"x": 2, "y": 0}


def test_breakdown_empty() -> None:
    assert breakdown_by([], "rung") == []


def test_condition_pass_rates() -> None:
    results = [
        ep("a", 1.0, conditions={"canary": True, "uptime": True}),
        ep("b", 0.0, conditions={"canary": True, "uptime": False}),
        ep("c", 0.0, conditions={"canary": False}),
        ep("d", 0.0),  # fleet never started: no conditions recorded
    ]
    rows = {r.key: r for r in condition_pass_rates(results)}
    assert set(rows) == {"canary", "uptime"}
    assert (rows["canary"].n, rows["canary"].successes) == (3, 2)
    assert (rows["uptime"].n, rows["uptime"].successes) == (2, 1)
    assert rows["canary"].group == "condition"
    assert rows["canary"].pass_at_1 == pytest.approx(2 / 3)


def test_condition_pass_rates_empty() -> None:
    assert condition_pass_rates([]) == []
