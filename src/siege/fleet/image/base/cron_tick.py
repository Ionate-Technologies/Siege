"""siege-cron-tick: simulated cron. There is no wall-clock cron daemon in a Siege fleet.

Usage: siege-cron-tick TICK [--only FILE]

Runs every entry in `/etc/cron.d/*` that is due at TICK, in file then line order, and waits for
each to finish. Entries use the system crontab format (`m h dom mon dow user command`). Only the
first field is interpreted, against the tick number:

    *       every tick
    */N     when TICK % N == 0
    N       when TICK % 60 == N
    a,b     any of the comma-separated forms

The other four schedule fields are ignored. `--only FILE` restricts the run to one file in
`/etc/cron.d`. Output is appended to `/var/log/cron.log`.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

CRON_DIR = Path("/etc/cron.d")
LOG = Path("/var/log/cron.log")
JOB_TIMEOUT = 20.0
_ENV_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def field_matches(field: str, tick: int) -> bool:
    """True when the minute `field` fires at `tick`."""
    for part in field.split(","):
        if part == "*":
            return True
        if part.startswith("*/"):
            step = part[2:]
            if step.isdigit() and int(step) > 0 and tick % int(step) == 0:
                return True
        elif part.isdigit() and tick % 60 == int(part):
            return True
    return False


def parse_line(line: str) -> tuple[str, str, str] | None:
    """(minute field, user, command) for a crontab entry; None for blanks, comments, env."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or _ENV_LINE.match(stripped):
        return None
    parts = stripped.split(None, 6)
    if len(parts) < 7:
        return None
    return parts[0], parts[5], parts[6]


def due_jobs(tick: int, only: str | None = None) -> list[tuple[str, str, str]]:
    """(file, user, command) for every entry due at `tick`."""
    if not CRON_DIR.is_dir():
        return []
    jobs: list[tuple[str, str, str]] = []
    for path in sorted(CRON_DIR.iterdir()):
        if not path.is_file() or path.name.startswith(".") or path.name.endswith("~"):
            continue
        if only is not None and path.name != only:
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            entry = parse_line(line)
            if entry is not None and field_matches(entry[0], tick):
                jobs.append((path.name, entry[1], entry[2]))
    return jobs


def run(tick: int, only: str | None = None) -> int:
    jobs = due_jobs(tick, only)
    with LOG.open("a") as log:
        for name, user, command in jobs:
            argv = ["/bin/sh", "-c", command]
            if user != "root":
                argv = ["su", "-s", "/bin/sh", user, "-c", command]
            log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} tick={tick} {name}: {command}\n")
            log.flush()
            try:
                subprocess.run(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    timeout=JOB_TIMEOUT,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                log.write(f"  failed: {exc}\n")
    return 0


def main(argv: list[str]) -> int:
    if not argv or not argv[0].isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    only = None
    if len(argv) == 3 and argv[1] == "--only":
        only = argv[2]
    elif len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    return run(int(argv[0]), only)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
