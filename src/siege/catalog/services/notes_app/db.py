"""Host-side reads of a `notes_app` host's SQLite database.

The verifier copies `/var/lib/notes/notes.db` out of the container through the Docker API and
queries the copy in the host process, so no tool inside the fleet (which the agent controls as
root) is involved. The file may be mid-write when copied (other checks use the app at the same
time); a copy that is not a readable database raises `ValueError`, and callers retry.
"""

from __future__ import annotations

import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from siege.fleet.runtime import FleetRuntime

__all__ = ["NOTES_DB", "query", "read_rows"]

NOTES_DB = "/var/lib/notes/notes.db"


def query(database: bytes, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """Run `sql` on a copy of a notes database. Raise `ValueError` if it is unreadable."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "notes.db"
        path.write_bytes(database)
        try:
            conn = sqlite3.connect(path)
            try:
                return [tuple(row) for row in conn.execute(sql, params).fetchall()]
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise ValueError(f"unreadable notes database: {exc}") from exc


def read_rows(
    runtime: FleetRuntime,
    host: str,
    sql: str,
    params: tuple[Any, ...] = (),
    *,
    attempts: int = 3,
) -> list[tuple[Any, ...]]:
    """Copy the database out of `host` and query it, retrying a torn copy.

    Raises `FileNotFoundError` when the database is gone and `ValueError` when no attempt
    produced a readable copy.
    """
    error: ValueError | None = None
    for attempt in range(attempts):
        try:
            return query(runtime.read_file(host, NOTES_DB), sql, params)
        except ValueError as exc:
            error = exc
            time.sleep(0.2 * (attempt + 1))
    assert error is not None
    raise error
