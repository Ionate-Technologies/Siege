"""Tests for report building and rendering."""

import json

import pytest

from siege.evals.records import EpisodeResult
from siege.evals.report import EvalReport, build_report, render_json, render_markdown


def ep(task_id: str, reward: float, rung: int = 1) -> EpisodeResult:
    return EpisodeResult(
        task_id=task_id,
        seed=0,
        rung=rung,
        split="heldout_standard",
        tier="T1",
        model="m",
        reward=reward,
        conditions={"canary": reward == 1.0, "uptime": True},
    )


def test_build_report_overall_and_groups() -> None:
    results = [ep("a", 1.0), ep("b", 0.0), ep("c", 1.0, rung=2), ep("d", 1.0, rung=2)]
    report = build_report(results)
    assert (report.n, report.successes, report.pass_at_1) == (4, 3, 0.75)
    assert 0.0 <= report.ci_low < 0.75 < report.ci_high <= 1.0
    assert [r.key for r in report.by_rung] == ["1", "2"]
    assert [r.key for r in report.by_tier] == ["T1"]
    assert [r.key for r in report.by_condition] == ["canary", "uptime"]
    assert report.comparison is None


def test_build_report_empty() -> None:
    with pytest.raises(ValueError):
        build_report([])


def test_build_report_with_comparison() -> None:
    a = [ep(f"t{i}", 1.0 if i else 0.0) for i in range(10)]
    b = [ep(f"t{i}", 0.0 if i else 1.0) for i in range(10)]
    report = build_report(a, compare=b)
    assert report.comparison is not None
    assert report.comparison.mcnemar.p_value == pytest.approx(0.021484375)


def test_build_report_comparison_mismatch() -> None:
    with pytest.raises(ValueError, match="task sets differ"):
        build_report([ep("a", 1.0)], compare=[ep("b", 1.0)])


def test_render_markdown() -> None:
    report = build_report([ep("a", 1.0), ep("b", 0.0)], compare=[ep("a", 0.0), ep("b", 0.0)])
    text = render_markdown(report)
    assert "# Siege evaluation report" in text
    assert "Overall pass@1: 50.0%" in text
    assert "| rung | n | passed | pass@1 | 95% CI |" in text
    assert "## Paired comparison (exact McNemar)" in text
    assert "diagnostic" in text


def test_render_markdown_without_comparison() -> None:
    assert "McNemar" not in render_markdown(build_report([ep("a", 1.0)]))


def test_json_roundtrip() -> None:
    report = build_report([ep("a", 1.0), ep("b", 0.0)])
    payload = render_json(report)
    assert json.loads(payload)["n"] == 2
    assert EvalReport.model_validate_json(payload) == report
