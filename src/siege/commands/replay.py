"""`siege replay`: show a stored trajectory."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from siege.commands.common import not_implemented


def command(
    trajectory: Annotated[Path, typer.Argument(help="Trajectory JSONL file.")],
) -> None:
    """Replay a trajectory file step by step."""
    # TODO(Phase 4, viewer task): render the trajectory.
    not_implemented("replay")
