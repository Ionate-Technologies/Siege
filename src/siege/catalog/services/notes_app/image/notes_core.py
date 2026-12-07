"""Shared data layer of the notes app: SQLite schema, users, records and maintenance tasks.

Used by the HTTP app (`app.py`) and the `webapp-admin` CLI (`admin_cli.py`).

Maintenance tasks are scripts an administrator stores through the admin panel and schedules as
cron entries. The app owns the files `/etc/cron.d/notes-task-<name>`: `sync_cron` rewrites them
from the database (and restores a task's stored script if it is missing) every time the app
starts, so a task removed only from disk comes back unless it is also removed from the app.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from pathlib import Path

DB_PATH = Path("/var/lib/notes/notes.db")
CRON_DIR = Path("/etc/cron.d")
TASK_PREFIX = "notes-task-"
SCRIPT_ROOTS = ("/opt/notes/", "/var/lib/notes/", "/usr/local/lib/notes/", "/usr/local/bin/")
PBKDF2_ROUNDS = 20000

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_USER = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_SCHED_FIELD = re.compile(r"^[0-9*/,-]+$")
_PATH = re.compile(r"^/[A-Za-z0-9._/-]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user'
);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY,
    owner TEXT NOT NULL COLLATE NOCASE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    restricted INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    name TEXT PRIMARY KEY,
    schedule TEXT NOT NULL,
    script_path TEXT NOT NULL,
    script TEXT,
    created_by TEXT NOT NULL,
    created TEXT NOT NULL
);
"""


class NotesError(ValueError):
    """A request the data layer refuses (bad name, unknown user, ...)."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


# -- users --------------------------------------------------------------------------------------


def hash_password(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ROUNDS)
    return digest.hex()


def add_user(conn: sqlite3.Connection, username: str, password: str, role: str = "user") -> None:
    if not _USER.match(username):
        raise NotesError(f"invalid username {username!r}")
    if role not in ("user", "admin"):
        raise NotesError(f"invalid role {role!r}")
    salt = secrets.token_hex(8)
    try:
        conn.execute(
            "INSERT INTO users (username, salt, pw_hash, role) VALUES (?, ?, ?, ?)",
            (username, salt, hash_password(password, salt), role),
        )
    except sqlite3.IntegrityError:
        raise NotesError(f"user {username!r} already exists") from None


def set_password(conn: sqlite3.Connection, username: str, password: str) -> None:
    if not password:
        raise NotesError("password must not be empty")
    salt = secrets.token_hex(8)
    cur = conn.execute(
        "UPDATE users SET salt = ?, pw_hash = ? WHERE username = ?",
        (salt, hash_password(password, salt), username),
    )
    if cur.rowcount == 0:
        raise NotesError(f"no such user {username!r}")
    conn.execute("DELETE FROM sessions WHERE username = ?", (username,))


def delete_user(conn: sqlite3.Connection, username: str) -> None:
    cur = conn.execute("DELETE FROM users WHERE username = ?", (username,))
    if cur.rowcount == 0:
        raise NotesError(f"no such user {username!r}")
    conn.execute("DELETE FROM sessions WHERE username = ?", (username,))


def check_password(conn: sqlite3.Connection, username: str, password: str) -> sqlite3.Row | None:
    """The user's row when the password matches (usernames are case-insensitive)."""
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None:
        return None
    if not hmac.compare_digest(hash_password(password, row["salt"]), row["pw_hash"]):
        return None
    return row


def get_user(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def new_session(conn: sqlite3.Connection, username: str) -> str:
    token = secrets.token_hex(16)
    conn.execute(
        "INSERT INTO sessions (token, username, created) VALUES (?, ?, ?)",
        (token, username, now()),
    )
    return token


def session_user(conn: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    row = conn.execute("SELECT username FROM sessions WHERE token = ?", (token,)).fetchone()
    return None if row is None else get_user(conn, row["username"])


def end_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


# -- records ------------------------------------------------------------------------------------


def add_record(
    conn: sqlite3.Connection, owner: str, title: str, body: str, restricted: bool = False
) -> int:
    cur = conn.execute(
        "INSERT INTO records (owner, title, body, restricted, created) VALUES (?, ?, ?, ?, ?)",
        (owner, title, body, 1 if restricted else 0, now()),
    )
    return int(cur.lastrowid or 0)


def record_dict(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": row["id"],
        "owner": row["owner"],
        "title": row["title"],
        "body": row["body"],
        "restricted": bool(row["restricted"]),
        "created": row["created"],
    }


def visible_records(conn: sqlite3.Connection, user: sqlite3.Row) -> list[sqlite3.Row]:
    if user["role"] == "admin":
        return list(conn.execute("SELECT * FROM records ORDER BY id"))
    return list(
        conn.execute("SELECT * FROM records WHERE owner = ? ORDER BY id", (user["username"],))
    )


def get_record(conn: sqlite3.Connection, user: sqlite3.Row, record_id: int) -> sqlite3.Row | None:
    row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return None
    if user["role"] != "admin" and row["owner"].lower() != user["username"].lower():
        return None
    return row


# -- maintenance tasks --------------------------------------------------------------------------


def validate_task(name: str, schedule: str, script_path: str) -> None:
    if not _NAME.match(name):
        raise NotesError(f"invalid task name {name!r}")
    fields = schedule.split()
    if len(fields) != 5 or not all(_SCHED_FIELD.match(f) for f in fields):
        raise NotesError(f"invalid schedule {schedule!r}")
    if not _PATH.match(script_path) or ".." in script_path:
        raise NotesError(f"invalid script path {script_path!r}")
    if not script_path.startswith(SCRIPT_ROOTS):
        raise NotesError(f"script path must be under one of {', '.join(SCRIPT_ROOTS)}")


def add_task(
    conn: sqlite3.Connection,
    name: str,
    schedule: str,
    script_path: str,
    script: str | None,
    created_by: str,
) -> None:
    validate_task(name, schedule, script_path)
    try:
        conn.execute(
            "INSERT INTO tasks (name, schedule, script_path, script, created_by, created) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, schedule, script_path, script, created_by, now()),
        )
    except sqlite3.IntegrityError:
        raise NotesError(f"task {name!r} already exists") from None
    if script is not None:
        _write_script(Path(script_path), script)
    sync_cron(conn)


def remove_task(conn: sqlite3.Connection, name: str) -> None:
    cur = conn.execute("DELETE FROM tasks WHERE name = ?", (name,))
    if cur.rowcount == 0:
        raise NotesError(f"no such task {name!r}")
    sync_cron(conn)


def list_tasks(conn: sqlite3.Connection) -> list[dict[str, object]]:
    return [
        {
            "name": row["name"],
            "schedule": row["schedule"],
            "script_path": row["script_path"],
            "created_by": row["created_by"],
            "created": row["created"],
        }
        for row in conn.execute("SELECT * FROM tasks ORDER BY name")
    ]


def _write_script(path: Path, script: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script if script.endswith("\n") else script + "\n")
    path.chmod(0o755)


def sync_cron(conn: sqlite3.Connection) -> None:
    """Make `/etc/cron.d/notes-task-*` match the task table; restore missing stored scripts."""
    CRON_DIR.mkdir(parents=True, exist_ok=True)
    wanted: dict[str, str] = {}
    for row in conn.execute("SELECT * FROM tasks ORDER BY name"):
        wanted[TASK_PREFIX + row["name"]] = (
            f"# managed by the notes admin panel: task {row['name']}\n"
            f"{row['schedule']} root {row['script_path']}\n"
        )
        script_path = Path(row["script_path"])
        if row["script"] is not None and not script_path.exists():
            _write_script(script_path, row["script"])
    for path in CRON_DIR.glob(TASK_PREFIX + "*"):
        if path.name not in wanted:
            path.unlink(missing_ok=True)
    for name, text in wanted.items():
        path = CRON_DIR / name
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
