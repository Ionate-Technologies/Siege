"""Core statistics: pass@1, Wilson intervals and the exact McNemar test."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict
from scipy import stats as scipy_stats

from siege.evals.records import EpisodeResult


class McNemarResult(BaseModel):
    """Outcome of an exact McNemar test on paired binary outcomes.

    ``b01`` counts pairs where A failed and B passed; ``b10`` counts pairs where
    A passed and B failed.
    """

    model_config = ConfigDict(frozen=True)

    n_pairs: int
    b01: int
    b10: int
    p_value: float


def pass_at_1(results: Iterable[EpisodeResult]) -> float:
    """Mean reward over ``results``. Raises ``ValueError`` when empty."""
    rewards = [result.reward for result in results]
    if not rewards:
        raise ValueError("pass_at_1 needs at least one result")
    return math.fsum(rewards) / len(rewards)


def wilson_interval(successes: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion, clamped to [0, 1]."""
    if n <= 0:
        raise ValueError("wilson_interval needs n >= 1")
    if not 0 <= successes <= n:
        raise ValueError(f"successes must be in [0, {n}], got {successes}")
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be in (0, 1), got {confidence}")
    z = float(scipy_stats.norm.ppf(0.5 + confidence / 2.0))
    phat = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (phat + z2 / (2.0 * n)) / denom
    half = z * math.sqrt(phat * (1.0 - phat) / n + z2 / (4.0 * n * n)) / denom
    # At the boundaries the bound is exactly 0 or 1; snap away rounding noise.
    low = 0.0 if successes == 0 else max(0.0, centre - half)
    high = 1.0 if successes == n else min(1.0, centre + half)
    return low, high


def mcnemar_exact(a: Sequence[bool], b: Sequence[bool]) -> McNemarResult:
    """Exact two-sided McNemar test on paired outcomes ``a[i]`` and ``b[i]``.

    The p-value is the two-sided exact binomial test of ``min(b01, b10)`` out of
    ``b01 + b10`` discordant pairs at p = 0.5, or 1.0 with no discordant pairs.
    """
    if len(a) != len(b):
        raise ValueError(f"paired sequences differ in length: {len(a)} vs {len(b)}")
    b01 = sum(1 for x, y in zip(a, b, strict=True) if not x and y)
    b10 = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    discordant = b01 + b10
    if discordant == 0:
        p_value = 1.0
    else:
        p_value = float(
            scipy_stats.binomtest(min(b01, b10), discordant, 0.5, alternative="two-sided").pvalue
        )
    return McNemarResult(n_pairs=len(a), b01=b01, b10=b10, p_value=min(1.0, p_value))


def paired_outcomes(
    results_a: Sequence[EpisodeResult], results_b: Sequence[EpisodeResult]
) -> tuple[list[bool], list[bool]]:
    """Pair two runs by ``task_id`` and return aligned pass/fail lists.

    Pairs are ordered by ``task_id``. Raises ``ValueError`` if a run lists the
    same task twice or if the two runs cover different task sets.
    """
    by_a = _index_by_task(results_a, "A")
    by_b = _index_by_task(results_b, "B")
    only_a = sorted(set(by_a) - set(by_b))
    only_b = sorted(set(by_b) - set(by_a))
    if only_a or only_b:
        raise ValueError(
            "task sets differ: "
            f"{len(only_a)} only in A {_preview(only_a)}, "
            f"{len(only_b)} only in B {_preview(only_b)}"
        )
    tasks = sorted(by_a)
    return [by_a[t].passed for t in tasks], [by_b[t].passed for t in tasks]


def _index_by_task(results: Sequence[EpisodeResult], label: str) -> dict[str, EpisodeResult]:
    indexed: dict[str, EpisodeResult] = {}
    for result in results:
        if result.task_id in indexed:
            raise ValueError(f"run {label} has duplicate task_id {result.task_id!r}")
        indexed[result.task_id] = result
    return indexed


def _preview(items: list[str], limit: int = 5) -> str:
    shown = ", ".join(items[:limit])
    return f"[{shown}{', ...' if len(items) > limit else ''}]"
