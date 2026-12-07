"""`siege split`: generate, gate and freeze task-set manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from siege.commands.common import not_implemented


def command(
    config: Annotated[Path, typer.Option(help="Split config, e.g. configs/splits.yaml.")] = Path(
        "configs/splits.yaml"
    ),
    out: Annotated[Path, typer.Option(help="Directory for the manifests.")] = Path("manifests"),
    check: Annotated[
        bool, typer.Option("--check", help="Verify existing manifests instead of writing.")
    ] = False,
) -> None:
    """Build the train, val, held-out standard and hard manifests."""
    # TODO(Phase 3, splits task): generate, gate and freeze manifests.
    not_implemented("split")
