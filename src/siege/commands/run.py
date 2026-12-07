"""`siege run`: play one episode and write its trajectory."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from siege.commands.common import not_implemented


class AgentChoice(StrEnum):
    """Scripted agents available from the CLI."""

    REFERENCE = "reference"
    NOOP = "noop"
    NUKE = "nuke"


def command(
    seed: Annotated[int, typer.Option(help="Fleet seed.")],
    rung: Annotated[int, typer.Option(min=1, help="Difficulty rung.")] = 1,
    agent: Annotated[AgentChoice, typer.Option(help="Scripted agent to run.")] = (
        AgentChoice.REFERENCE
    ),
    out: Annotated[Path, typer.Option(help="Directory for the trajectory and score.")] = Path(
        "runs"
    ),
) -> None:
    """Run one episode with a scripted agent and print its score."""
    # TODO(Phase 0, env task): build the fleet, run the agent, score, write the trajectory.
    not_implemented("run")
