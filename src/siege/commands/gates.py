"""`siege gates`: run every admission gate over a seed range."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from siege.commands.common import not_implemented, parse_seed_range


def command(
    seeds: Annotated[str, typer.Option(help="Seed range, e.g. 1-5.")],
    rung: Annotated[int, typer.Option(min=1, help="Difficulty rung.")] = 1,
    out: Annotated[Path, typer.Option(help="Directory for the JSON and Markdown report.")] = Path(
        "reports"
    ),
) -> None:
    """Run every admission gate for every seed and write a report."""
    try:
        parse_seed_range(seeds)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--seeds") from exc
    # TODO(Phase 0, gates task): run siege.gates over the seeds and write the reports.
    not_implemented("gates")
