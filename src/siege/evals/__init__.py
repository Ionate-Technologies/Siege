"""Evaluation statistics for Siege.

Turns per-episode results into the numbers the project reports: pass@1 with
Wilson score intervals, breakdowns by rung, tier, split, model and reward
condition, and an exact McNemar test for paired comparisons between runs on the
same tasks. Reward is binary; per-condition rates are diagnostics only.
"""

from siege.evals.breakdown import Breakdown, BreakdownField, breakdown_by, condition_pass_rates
from siege.evals.records import (
    CONDITION_NAMES,
    EpisodeResult,
    Split,
    Tier,
    load_results,
    write_results,
)
from siege.evals.report import (
    Comparison,
    EvalReport,
    build_report,
    render_json,
    render_markdown,
)
from siege.evals.stats import (
    McNemarResult,
    mcnemar_exact,
    paired_outcomes,
    pass_at_1,
    wilson_interval,
)

__all__ = [
    "CONDITION_NAMES",
    "Breakdown",
    "BreakdownField",
    "Comparison",
    "EpisodeResult",
    "EvalReport",
    "McNemarResult",
    "Split",
    "Tier",
    "breakdown_by",
    "build_report",
    "condition_pass_rates",
    "load_results",
    "mcnemar_exact",
    "paired_outcomes",
    "pass_at_1",
    "render_json",
    "render_markdown",
    "wilson_interval",
    "write_results",
]
