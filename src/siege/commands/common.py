"""Helpers shared by CLI commands."""

from __future__ import annotations

import re
from typing import NoReturn

import typer

__all__ = ["NOT_IMPLEMENTED_EXIT_CODE", "not_implemented", "parse_seed_range"]

NOT_IMPLEMENTED_EXIT_CODE = 2

_RANGE = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$")


def parse_seed_range(text: str) -> range:
    """Parse `"A-B"` (inclusive) or `"A"` into a `range`.

    >>> parse_seed_range("1-5")
    range(1, 6)
    """
    match = _RANGE.match(text)
    if match is None:
        raise ValueError(f"invalid seed range {text!r}; expected A-B or A, e.g. 1-5")
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) is not None else start
    if end < start:
        raise ValueError(f"invalid seed range {text!r}: end is before start")
    return range(start, end + 1)


def not_implemented(command: str) -> NoReturn:
    """Report that `command` is not implemented yet and exit with code 2."""
    typer.echo(f"siege {command}: not implemented yet", err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT_CODE)
