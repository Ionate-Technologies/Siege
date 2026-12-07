"""`siege gates`: run every admission gate over a seed range and write the reports.

Prints one line per gate per seed as it finishes, then a summary table, and writes
`<out>/gates-rung<R>-seeds<A>-<B>.json` and `.md`. Episode trajectories go under
`<out>/gates-trajectories/`.

Exit codes: 0 when every seed is admitted (no gate failed; `stub` gates and known-open reward
hacks do not block), 1 when any seed is not admitted or on an internal error, 2 for usage
errors (bad seed range, unknown rung or gate, a rung the catalogue cannot satisfy yet).
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Annotated, Any

import typer

from siege.catalog.registry import load_catalog
from siege.commands.common import parse_seed_range
from siege.fleet.generator import CatalogueTooSmallError, generate_fleet
from siege.gates.base import GateResult
from siege.gates.registry import discover_gates
from siege.gates.report import render_summary, write_reports
from siege.gates.runner import run_gates, select_gates
from siege.rungs import get_rung

USAGE_EXIT_CODE = 2
NOT_ADMITTED_EXIT_CODE = 1


def _runner_overrides() -> dict[str, Any]:
    """Extra `run_gates` arguments (tests replace this to run without Docker)."""
    return {}


def _fail(message: str, code: int = USAGE_EXIT_CODE) -> typer.Exit:
    typer.echo(f"siege gates: {message}", err=True)
    return typer.Exit(code)


def command(
    seeds: Annotated[str, typer.Option(help="Seed range, e.g. 1-5.")],
    rung: Annotated[int, typer.Option(min=1, help="Difficulty rung.")] = 1,
    out: Annotated[Path, typer.Option(help="Directory for the JSON and Markdown report.")] = Path(
        "reports"
    ),
    gate: Annotated[
        list[str] | None,
        typer.Option("--gate", help="Run only this gate (repeatable). Default: every gate."),
    ] = None,
    jobs: Annotated[int, typer.Option(min=1, help="Seeds to run concurrently.")] = 1,
) -> None:
    """Run every admission gate for every seed and write a report."""
    try:
        seed_range = parse_seed_range(seeds)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--seeds") from exc
    try:
        config = get_rung(rung)
    except KeyError as exc:
        raise _fail(str(exc.args[0])) from None
    overrides = _runner_overrides()
    try:
        select_gates(gate, overrides.get("available") or discover_gates())
    except ValueError as exc:
        raise _fail(str(exc)) from None
    try:
        generate_fleet(seed_range[0], config, overrides.get("catalog") or load_catalog())
    except CatalogueTooSmallError as exc:
        raise _fail(f"rung {rung} is not playable yet:\n{exc}") from None

    lock = threading.Lock()
    width = max(len(g.name) for g in overrides.get("available") or discover_gates())

    def progress(seed: int, result: GateResult) -> None:
        detail = result.detail if len(result.detail) <= 160 else result.detail[:157] + "..."
        with lock:
            typer.echo(
                f"seed {seed:<4} {result.name:<{width}}  {result.status.value.upper():<4}  "
                f"{result.seconds:6.1f}s  {detail}"
            )

    typer.echo(
        f"siege gates: rung {rung}, seeds {seed_range[0]}-{seed_range[-1]}"
        + (f", gates {', '.join(gate)}" if gate else "")
    )
    try:
        report = run_gates(
            seed_range,
            config,
            gates=gate,
            trajectory_dir=out / "gates-trajectories",
            progress=progress,
            jobs=jobs,
            **overrides,
        )
    except CatalogueTooSmallError as exc:
        raise _fail(f"rung {rung} is not playable yet:\n{exc}") from None
    except Exception as exc:
        raise _fail(f"internal error: {type(exc).__name__}: {exc}", 1) from None
    json_path, md_path = write_reports(report, out)
    typer.echo("")
    typer.echo(render_summary(report))
    typer.echo(f"reports: {json_path} and {md_path}")
    if not report.all_admitted:
        raise typer.Exit(NOT_ADMITTED_EXIT_CODE)
