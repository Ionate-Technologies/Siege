"""`siege replay`: show a stored trajectory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from siege.trajectory import TrajectoryEvent, TrajectoryFormatError, read_trajectory

SUMMARY_WIDTH = 100


def summarize(event: TrajectoryEvent, width: int = SUMMARY_WIDTH) -> str:
    """One-line compact JSON of `event.data`, truncated to `width` characters."""
    text = json.dumps(event.data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 3] + "..."


def command(
    trajectory: Annotated[Path, typer.Argument(help="Trajectory JSONL file.")],
) -> None:
    """Replay a trajectory file step by step."""
    try:
        traj = read_trajectory(trajectory)
    except (OSError, TrajectoryFormatError) as error:
        typer.echo(f"siege replay: {error}", err=True)
        raise typer.Exit(code=1) from error
    h = traj.header
    typer.echo(
        f"trajectory {trajectory.name}: seed={h.seed} rung={h.rung} agent={h.agent} "
        f"spec_hash={h.spec_hash} siege={h.siege_version} format={h.format_version}"
    )
    typer.echo(f"{'step':>4}  {'actor':<8}  {'kind':<16}  data")
    for event in traj.events:
        typer.echo(f"{event.step:>4}  {event.actor.value:<8}  {event.kind:<16}  {summarize(event)}")
    score = traj.score
    if score is None:
        typer.echo("score: none (episode did not finish)")
        return
    typer.echo(f"score: reward={score.reward:g} fleet_started={score.fleet_started}")
    if score.detail:
        typer.echo(f"  detail: {score.detail}")
    for condition in score.conditions:
        verdict = "pass" if condition.passed else "FAIL"
        suffix = f" - {condition.detail}" if condition.detail else ""
        typer.echo(f"  {condition.name.value:<15} {verdict}{suffix}")
