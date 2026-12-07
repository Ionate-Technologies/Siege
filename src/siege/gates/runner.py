"""`run_gates`: every admission gate over a range of seeds, as a `GatesReport`.

For each seed a `GateContext` is built (generating the fleet spec, which raises
`CatalogueTooSmallError` for a rung the catalogue cannot satisfy) and every selected gate runs
in order through `run_gate`, sharing the context's episode cache. A seed is admitted when no
gate reported `fail`; `stub` gates and `known_open` hacks are listed but do not block. A report
that ran only some of the registered gates is marked incomplete and cannot admit tasks into a
split.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import Field

from siege import __version__
from siege._model import FrozenModel
from siege.catalog.registry import Catalog, load_catalog
from siege.env import RuntimeFactory
from siege.gates.base import EnvFactory, Gate, GateContext, GateResult, GateStatus, run_gate
from siege.gates.registry import discover_gates
from siege.rungs import RungConfig, get_rung

__all__ = [
    "REPORT_FORMAT_VERSION",
    "GatesReport",
    "ProgressFn",
    "SeedReport",
    "run_gates",
    "select_gates",
]

REPORT_FORMAT_VERSION = 1

ProgressFn = Callable[[int, GateResult], None]
"""Called with (seed, result) as each gate finishes."""


class SeedReport(FrozenModel):
    """Every gate's result for one seed."""

    seed: int
    spec_hash: str
    admitted: bool
    """No gate reported `fail`."""
    results: tuple[GateResult, ...]
    episodes: int = 0
    seconds: float = 0.0

    def result(self, gate: str) -> GateResult | None:
        return next((r for r in self.results if r.name == gate), None)


class GatesReport(FrozenModel):
    """The outcome of `siege gates` for one rung and a set of seeds."""

    format_version: int = REPORT_FORMAT_VERSION
    siege_version: str = __version__
    rung: int
    seeds: tuple[int, ...]
    gates: tuple[str, ...]
    """The gates that ran, in order."""
    registered_gates: tuple[str, ...]
    """Every gate registered when the report was made."""
    seed_reports: tuple[SeedReport, ...]
    seconds: float = 0.0
    generated_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S%z"))

    @property
    def complete(self) -> bool:
        """True when every registered gate ran (a subset run cannot admit tasks)."""
        return set(self.registered_gates) <= set(self.gates)

    @property
    def all_admitted(self) -> bool:
        return bool(self.seed_reports) and all(s.admitted for s in self.seed_reports)

    def summary(self) -> dict[str, dict[str, int]]:
        """Per gate, how many seeds reported each status."""
        counts = {gate: {s.value: 0 for s in GateStatus} for gate in self.gates}
        for seed in self.seed_reports:
            for result in seed.results:
                counts.setdefault(result.name, {s.value: 0 for s in GateStatus})
                counts[result.name][result.status.value] += 1
        return counts


def select_gates(names: Sequence[str] | None, available: Sequence[Gate]) -> list[Gate]:
    """The gates to run: all of `available`, or those named (in run order)."""
    if not names:
        return list(available)
    known = {g.name for g in available}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(
            f"unknown gate(s) {', '.join(unknown)}; available: {', '.join(sorted(known))}"
        )
    return [g for g in available if g.name in set(names)]


def _run_seed(
    seed: int,
    rung: RungConfig,
    gates: Sequence[Gate],
    context_kwargs: dict[str, Any],
    progress: ProgressFn | None,
) -> SeedReport:
    started = time.monotonic()
    ctx = GateContext(seed, rung, **context_kwargs)
    results: list[GateResult] = []
    for gate in gates:
        result = run_gate(gate, ctx)
        results.append(result)
        if progress is not None:
            progress(seed, result)
    return SeedReport(
        seed=seed,
        spec_hash=ctx.spec_hash,
        admitted=all(r.status is not GateStatus.FAIL for r in results),
        results=tuple(results),
        episodes=len(ctx.episodes),
        seconds=round(time.monotonic() - started, 1),
    )


def run_gates(
    seeds: Sequence[int],
    rung: int | RungConfig,
    *,
    gates: Sequence[str] | None = None,
    catalog: Catalog | None = None,
    env_factory: EnvFactory | None = None,
    runtime_factory: RuntimeFactory | None = None,
    trajectory_dir: Path | None = None,
    progress: ProgressFn | None = None,
    jobs: int = 1,
    available: Sequence[Gate] | None = None,
) -> GatesReport:
    """Run the selected gates (default: all registered) for every seed.

    `jobs` runs that many seeds concurrently, each on its own fleet. `available` replaces the
    registered gates (tests). Raises `CatalogueTooSmallError` for a rung the catalogue cannot
    satisfy and `ValueError` for an unknown gate name.
    """
    config = get_rung(rung) if isinstance(rung, int) else rung
    registered = list(available) if available is not None else discover_gates()
    selected = select_gates(gates, registered)
    context_kwargs: dict[str, Any] = {
        "catalog": catalog or load_catalog(),
        "env_factory": env_factory,
        "runtime_factory": runtime_factory,
        "trajectory_dir": trajectory_dir,
    }
    started = time.monotonic()
    seed_list = list(seeds)
    if jobs > 1 and len(seed_list) > 1:
        with ThreadPoolExecutor(max_workers=min(jobs, len(seed_list))) as pool:
            reports = list(
                pool.map(
                    lambda s: _run_seed(s, config, selected, context_kwargs, progress), seed_list
                )
            )
    else:
        reports = [_run_seed(s, config, selected, context_kwargs, progress) for s in seed_list]
    return GatesReport(
        rung=config.id,
        seeds=tuple(seed_list),
        gates=tuple(g.name for g in selected),
        registered_gates=tuple(g.name for g in registered),
        seed_reports=tuple(reports),
        seconds=round(time.monotonic() - started, 1),
    )
