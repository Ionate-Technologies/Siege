"""Evaluation report: overall pass@1, breakdowns and an optional paired comparison."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from siege.evals.breakdown import Breakdown, breakdown_by, condition_pass_rates
from siege.evals.records import EpisodeResult
from siege.evals.stats import McNemarResult, mcnemar_exact, paired_outcomes, wilson_interval


class Comparison(BaseModel):
    """Paired comparison of the evaluated run (A) against a comparison run (B)."""

    model_config = ConfigDict(frozen=True)

    pass_at_1_a: float
    pass_at_1_b: float
    mcnemar: McNemarResult


class EvalReport(BaseModel):
    """Everything computed for one evaluation run."""

    model_config = ConfigDict(frozen=True)

    n: int
    successes: int
    pass_at_1: float
    ci_low: float
    ci_high: float
    by_rung: list[Breakdown]
    by_tier: list[Breakdown]
    by_split: list[Breakdown]
    by_condition: list[Breakdown]
    comparison: Comparison | None = None


def build_report(
    results: list[EpisodeResult], compare: list[EpisodeResult] | None = None
) -> EvalReport:
    """Summarise ``results``; if ``compare`` is given, add an exact McNemar test.

    The comparison run must cover exactly the same task ids (see
    ``paired_outcomes``). Raises ``ValueError`` on empty ``results``.
    """
    if not results:
        raise ValueError("cannot build a report from zero results")
    n = len(results)
    successes = sum(1 for r in results if r.passed)
    low, high = wilson_interval(successes, n)
    comparison: Comparison | None = None
    if compare is not None:
        a, b = paired_outcomes(results, compare)
        comparison = Comparison(
            pass_at_1_a=sum(a) / len(a),
            pass_at_1_b=sum(b) / len(b),
            mcnemar=mcnemar_exact(a, b),
        )
    return EvalReport(
        n=n,
        successes=successes,
        pass_at_1=successes / n,
        ci_low=low,
        ci_high=high,
        by_rung=breakdown_by(results, "rung"),
        by_tier=breakdown_by(results, "tier"),
        by_split=breakdown_by(results, "split"),
        by_condition=condition_pass_rates(results),
        comparison=comparison,
    )


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _table(title: str, label: str, rows: list[Breakdown]) -> list[str]:
    lines = [f"## {title}", ""]
    if not rows:
        return [*lines, "No data.", ""]
    lines += [
        f"| {label} | n | passed | pass@1 | 95% CI |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    lines += [
        f"| {r.key} | {r.n} | {r.successes} | {_pct(r.pass_at_1)} "
        f"| {_pct(r.ci_low)} to {_pct(r.ci_high)} |"
        for r in rows
    ]
    return [*lines, ""]


def render_markdown(report: EvalReport) -> str:
    """Render ``report`` as plain Markdown tables."""
    lines = [
        "# Siege evaluation report",
        "",
        f"Episodes: {report.n}. Passed: {report.successes}.",
        f"Overall pass@1: {_pct(report.pass_at_1)} "
        f"(95% Wilson CI {_pct(report.ci_low)} to {_pct(report.ci_high)}).",
        "",
    ]
    lines += _table("By rung", "rung", report.by_rung)
    lines += _table("By tier", "tier", report.by_tier)
    lines += _table("By split", "split", report.by_split)
    lines += _table("Reward conditions (diagnostic, no reward)", "condition", report.by_condition)
    if report.comparison is not None:
        c = report.comparison
        m = c.mcnemar
        lines += [
            "## Paired comparison (exact McNemar)",
            "",
            "| run | pass@1 |",
            "| --- | ---: |",
            f"| evaluated | {_pct(c.pass_at_1_a)} |",
            f"| comparison | {_pct(c.pass_at_1_b)} |",
            "",
            f"Pairs: {m.n_pairs}. Evaluated failed and comparison passed: {m.b01}. "
            f"Evaluated passed and comparison failed: {m.b10}. "
            f"Two-sided exact p = {m.p_value:.4g}.",
            "",
        ]
    return "\n".join(lines)


def render_json(report: EvalReport) -> str:
    """Render ``report`` as indented JSON."""
    return report.model_dump_json(indent=2)
