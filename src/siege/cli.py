"""Command-line interface for Siege."""

import typer

from siege import __version__
from siege.commands import evals, gates, replay, run, split

app = typer.Typer(
    name="siege",
    help=(
        "Siege: a reinforcement-learning environment for incident response. "
        "A defender agent removes a scripted attacker's footholds from a live server fleet; "
        "a verifier outside the fleet gives a binary, fail-closed reward."
    ),
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """Siege: defend a live server fleet against a scripted attacker."""


@app.command()
def version() -> None:
    """Print the installed Siege version."""
    typer.echo(__version__)


# Each command lives in its own module under siege.commands; edit that module, not this file.
app.command("run")(run.command)
app.command("gates")(gates.command)
app.command("split")(split.command)
app.command("eval")(evals.command)
app.command("replay")(replay.command)
