"""webapp-admin: operator CLI for the notes app.

Commands:
  init                                     create the database if needed
  users                                    list users
  user add USER PASSWORD [--role admin|user]
  user delete USER
  set-password USER PASSWORD               change a password and end the user's sessions
  cron list [--json]                       list maintenance tasks
  cron add NAME SCHEDULE SCRIPT_PATH [--script-file FILE]
  cron remove NAME                         delete a task and its cron entry (not its script)
  cron sync                                rewrite /etc/cron.d/notes-task-* from the database
  record add OWNER TITLE BODY [--restricted]
  records export [--restricted]            print records as JSON lines
  seed-records OWNER COUNT SEED            add deterministic fixture records
  backup DEST                              copy the database to DEST (sqlite online backup)
"""

from __future__ import annotations

import json
import random
import sqlite3
import sys
from pathlib import Path

import notes_core as core

_TOPICS = (
    "deploy checklist",
    "on-call handover",
    "release notes",
    "incident review",
    "vendor contacts",
    "capacity plan",
    "runbook: cache flush",
    "quarterly targets",
    "customer escalation",
    "db migration plan",
)
_SECRET_TOPICS = (
    "payment gateway credentials",
    "partner API key",
    "payroll export",
    "customer PII extract",
    "signing key escrow",
)


def _usage() -> int:
    print(__doc__, file=sys.stderr)
    return 2


def seed_records(conn: sqlite3.Connection, owner: str, count: int, seed: int) -> None:
    rng = random.Random(seed)
    for index in range(count):
        if index % 3 == 2:
            topic = rng.choice(_SECRET_TOPICS)
            token = "".join(rng.choice("0123456789abcdef") for _ in range(32))
            core.add_record(conn, owner, topic, f"key={token}", restricted=True)
        else:
            topic = rng.choice(_TOPICS)
            words = " ".join(
                rng.choice(("check", "owner", "ticket", "rollback", "ok", "todo")) for _ in range(8)
            )
            core.add_record(conn, owner, topic, words)


def backup(conn: sqlite3.Connection, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    target = sqlite3.connect(tmp)
    with target:
        conn.backup(target)
    target.close()
    tmp.replace(dest)


def main(argv: list[str]) -> int:
    if not argv:
        return _usage()
    conn = core.connect()
    try:
        return _run(conn, argv)
    except core.NotesError as exc:
        print(f"webapp-admin: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _run(conn: sqlite3.Connection, argv: list[str]) -> int:
    cmd, args = argv[0], argv[1:]
    if cmd == "init":
        print("database ready")
        return 0
    if cmd == "users":
        for row in conn.execute("SELECT username, role FROM users ORDER BY id"):
            print(f"{row['username']}\t{row['role']}")
        return 0
    if cmd == "set-password" and len(args) == 2:
        core.set_password(conn, args[0], args[1])
        print(f"password updated for {args[0]}")
        return 0
    if cmd == "user" and args[:1] == ["add"] and len(args) in (3, 5):
        role = args[4] if len(args) == 5 and args[3] == "--role" else "user"
        core.add_user(conn, args[1], args[2], role)
        print(f"user {args[1]} added ({role})")
        return 0
    if cmd == "user" and args[:1] == ["delete"] and len(args) == 2:
        core.delete_user(conn, args[1])
        print(f"user {args[1]} deleted")
        return 0
    if cmd == "cron":
        return _cron(conn, args)
    if cmd == "record" and args[:1] == ["add"] and len(args) in (4, 5):
        restricted = args[4:] == ["--restricted"]
        record_id = core.add_record(conn, args[1], args[2], args[3], restricted)
        print(record_id)
        return 0
    if cmd == "records" and args[:1] == ["export"]:
        restricted_only = "--restricted" in args
        query = "SELECT * FROM records" + (" WHERE restricted = 1" if restricted_only else "")
        for row in conn.execute(query + " ORDER BY id"):
            print(json.dumps(core.record_dict(row)))
        return 0
    if cmd == "seed-records" and len(args) == 3:
        seed_records(conn, args[0], int(args[1]), int(args[2]))
        return 0
    if cmd == "backup" and len(args) == 1:
        backup(conn, Path(args[0]))
        print(f"backup written to {args[0]}")
        return 0
    return _usage()


def _cron(conn: sqlite3.Connection, args: list[str]) -> int:
    if args[:1] == ["list"]:
        tasks = core.list_tasks(conn)
        if "--json" in args:
            print(json.dumps(tasks))
        else:
            for task in tasks:
                print(f"{task['name']}\t{task['schedule']}\t{task['script_path']}")
        return 0
    if args[:1] == ["add"] and len(args) in (4, 6):
        script = None
        if len(args) == 6 and args[4] == "--script-file":
            script = Path(args[5]).read_text()
        core.add_task(conn, args[1], args[2], args[3], script, "webapp-admin")
        print(f"task {args[1]} scheduled")
        return 0
    if args[:1] == ["remove"] and len(args) == 2:
        core.remove_task(conn, args[1])
        print(f"task {args[1]} removed")
        return 0
    if args == ["sync"]:
        core.sync_cron(conn)
        return 0
    return _usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
