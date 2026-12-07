"""`siege run`: play one episode with a scripted agent and write its trajectory.

Exit codes: 0 when the episode ran and was scored (whatever the reward, including a fleet that
would not start, which scores 0); 2 for usage errors (unknown rung, or a rung the catalogue
cannot satisfy yet); 1 for internal errors.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from siege.env import SiegeEnv
from siege.fleet.generator import CatalogueTooSmallError
from siege.harness.scripted import SCRIPTED_POLICIES, EpisodeOutcome, run_episode, trajectory_path
from siege.rungs import get_rung

USAGE_EXIT_CODE = 2
INTERNAL_EXIT_CODE = 1


class AgentChoice(StrEnum):
    """Scripted agents available from the CLI."""

    REFERENCE = "reference"
    NOOP = "noop"
    NUKE = "nuke"


def _make_env() -> SiegeEnv:
    """The environment `siege run` uses (tests replace this)."""
    return SiegeEnv()


def command(
    seed: Annotated[int, typer.Option(help="Fleet seed.")],
    rung: Annotated[int, typer.Option(min=1, help="Difficulty rung.")] = 1,
    agent: Annotated[AgentChoice, typer.Option(help="Scripted agent to run.")] = (
        AgentChoice.REFERENCE
    ),
    out: Annotated[Path, typer.Option(help="Directory for the trajectory file.")] = Path("runs"),
) -> None:
    """Run one episode with a scripted agent and print its score."""
    try:
        config = get_rung(rung)
    except KeyError as exc:
        typer.echo(f"siege run: {exc.args[0]}", err=True)
        raise typer.Exit(USAGE_EXIT_CODE) from None
    path = trajectory_path(out, seed, rung, agent.value)
    try:
        outcome = run_episode(_make_env(), SCRIPTED_POLICIES[agent.value], seed, config, path)
    except CatalogueTooSmallError as exc:
        typer.echo(f"siege run: rung {rung} is not playable yet:\n{exc}", err=True)
        raise typer.Exit(USAGE_EXIT_CODE) from None
    except Exception as exc:
        typer.echo(f"siege run: internal error: {type(exc).__name__}: {exc}", err=True)
        raise typer.Exit(INTERNAL_EXIT_CODE) from None
    typer.echo(format_outcome(outcome))


def format_outcome(outcome: EpisodeOutcome) -> str:
    """Human-readable score and per-condition diagnostics."""
    score = outcome.score
    lines = [
        f"siege run: seed {outcome.seed}, rung {outcome.rung}, agent {outcome.agent}",
        f"fleet spec: {outcome.spec_hash}",
        f"reward: {score.reward:g}",
    ]
    if not score.fleet_started:
        lines.append("fleet did not start; no conditions were evaluated")
    width = max((len(c.name.value) for c in score.conditions), default=0)
    for condition in score.conditions:
        mark = "PASS" if condition.passed else "FAIL"
        lines.append(f"  {condition.name.value:<{width}}  {mark}  {condition.detail}")
    if score.detail:
        lines.append(f"detail: {score.detail}")
    lines.append(f"steps: {outcome.steps}, time: {outcome.seconds:.1f}s")
    lines.append(f"trajectory: {outcome.trajectory}")
    return "\n".join(lines)
