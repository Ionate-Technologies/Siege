"""`siege eval`: score tables from stored results."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from siege.commands.common import not_implemented


def command(
    results: Annotated[
        list[Path], typer.Option(help="Results file or directory; repeat for several.")
    ],
    compare: Annotated[
        bool,
        typer.Option("--compare", help="Paired exact McNemar test between the result sets."),
    ] = False,
    out: Annotated[Path, typer.Option(help="Directory for the eval report.")] = Path("reports"),
) -> None:
    """Report pass@1 with Wilson intervals, breakdowns and paired comparisons."""
    # TODO(Phase 0, evals task): pass@1, Wilson 95% interval, exact McNemar, breakdowns.
    not_implemented("eval")
