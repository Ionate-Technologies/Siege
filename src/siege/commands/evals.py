"""`siege eval`: score tables from stored results."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from siege.evals import build_report, load_results, render_json, render_markdown


def command(
    results: Annotated[list[Path], typer.Option(help="Results JSONL file; repeat for several.")],
    compare: Annotated[
        Path | None,
        typer.Option(help="Second results file; adds an exact McNemar paired comparison."),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(help="Directory for report.md and report.json; print Markdown if omitted."),
    ] = None,
) -> None:
    """Report pass@1 with Wilson intervals, breakdowns and paired comparisons."""
    try:
        episodes = load_results(results)
        other = load_results([compare]) if compare is not None else None
        report = build_report(episodes, other)
    except (OSError, ValueError) as error:
        typer.echo(f"siege eval: {error}", err=True)
        raise typer.Exit(code=1) from error
    markdown = render_markdown(report)
    if out is None:
        typer.echo(markdown)
        return
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(markdown, encoding="utf-8", newline="\n")
    (out / "report.json").write_text(render_json(report) + "\n", encoding="utf-8", newline="\n")
    typer.echo(f"wrote {out / 'report.md'} and {out / 'report.json'}")
