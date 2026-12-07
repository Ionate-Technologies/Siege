"""siege-boot: container entrypoint (runs under Docker's init).

Starts every enabled service with `svc boot`, marks the container ready with `/run/siege-ready`
and then waits until the container is stopped. Nothing respawns services that stop later.
"""

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path

READY = Path("/run/siege-ready")


def main() -> int:
    READY.unlink(missing_ok=True)
    for stale in Path("/run/svc").glob("*.pid") if Path("/run/svc").is_dir() else []:
        stale.unlink(missing_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    result = subprocess.run(["svc", "boot"], check=False)
    # Write then rename, so a reader never sees an empty or partial marker.
    tmp = READY.with_name(READY.name + ".tmp")
    tmp.write_text(f"{result.returncode}\n")
    tmp.replace(READY)
    while True:
        signal.pause()


if __name__ == "__main__":
    sys.exit(main())
