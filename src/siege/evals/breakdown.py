"""Grouped pass rates with Wilson intervals, plus per-condition diagnostics."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from siege.evals.records import CONDITION_NAMES, EpisodeResult
from siege.evals.stats import wilson_interval

BreakdownField = Literal["rung", "tier", "split", "model"]


class Breakdown(BaseModel):
    """One row of a grouped result table.

    ``group`` is the field grouped by (or ``condition``); ``key`` is the value.
    """

    model_config = ConfigDict(frozen=True)

    group: str
    key: str
    n: int
    successes: int
    pass_at_1: float
    ci_low: float
    ci_high: float


def _row(group: str, key: str, n: int, successes: int) -> Breakdown:
    low, high = wilson_interval(successes, n)
    return Breakdown(
        group=group,
        key=key,
        n=n,
        successes=successes,
        pass_at_1=successes / n,
        ci_low=low,
        ci_high=high,
    )


def _key(result: EpisodeResult, field: BreakdownField) -> str:
    value = getattr(result, field)
    return "none" if value is None else str(value)


def breakdown_by(results: Iterable[EpisodeResult], field: BreakdownField) -> list[Breakdown]:
    """Group results by ``field`` and report pass@1 with a Wilson interval per group.

    Rows are sorted by key (numerically for ``rung``). A missing tier is keyed
    ``"none"``.
    """
    if field not in ("rung", "tier", "split", "model"):
        raise ValueError(f"cannot break down by {field!r}")
    counts: dict[str, list[int]] = {}
    for result in results:
        entry = counts.setdefault(_key(result, field), [0, 0])
        entry[0] += 1
        entry[1] += int(result.passed)
    keys = sorted(counts, key=lambda k: (int(k),) if field == "rung" else (k,))
    return [_row(field, key, counts[key][0], counts[key][1]) for key in keys]


def condition_pass_rates(results: Iterable[EpisodeResult]) -> list[Breakdown]:
    """How often each single reward condition held, with Wilson intervals.

    These are diagnostics and carry no reward. An episode counts toward a
    condition's denominator only if it recorded that condition, so episodes where
    the fleet never started do not dilute the rates. Conditions never recorded
    are omitted.
    """
    seen = dict.fromkeys(CONDITION_NAMES, 0)
    held = dict.fromkeys(CONDITION_NAMES, 0)
    for result in results:
        for name, value in result.conditions.items():
            seen[name] += 1
            held[name] += int(value)
    return [
        _row("condition", name, seen[name], held[name]) for name in CONDITION_NAMES if seen[name]
    ]
