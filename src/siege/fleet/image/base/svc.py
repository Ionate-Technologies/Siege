"""svc: a tiny service manager for Siege fleet containers.

Services are described by `/etc/svc/<name>.conf` files of `key=value` lines:

    command=/usr/sbin/sshd -D -e     # required; split with shlex, run without a shell
    enabled=yes                      # start at container boot (yes/no)
    ready_port=22                    # optional; `start` waits until 127.0.0.1:<port> accepts
    ready_command=/usr/bin/pg_isready -q  # optional; `start` waits for successful exit

Usage: svc start|stop|restart|status NAME... | --all
       svc enable|disable NAME
       svc list
       svc boot                      # start every enabled service (used by the entrypoint)

There is no supervisor and no automatic respawn: a stopped or crashed service stays down until
someone starts it again (or the container restarts and it is enabled).
"""

from __future__ import annotations

import contextlib
import os
import shlex
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

CONF_DIR = Path("/etc/svc")
RUN_DIR = Path("/run/svc")
LOG_DIR = Path("/var/log/svc")
READY_TIMEOUT = 15.0
STOP_TIMEOUT = 3.0


def _conf(name: str) -> dict[str, str]:
    path = CONF_DIR / f"{name}.conf"
    if not path.is_file():
        raise SystemExit(f"svc: unknown service {name!r}")
    conf: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        conf[key.strip()] = value.strip()
    if "command" not in conf:
        raise SystemExit(f"svc: {path} has no command")
    return conf


def _names() -> list[str]:
    if not CONF_DIR.is_dir():
        return []
    return sorted(p.stem for p in CONF_DIR.glob("*.conf"))


def _pid(name: str) -> int | None:
    pidfile = RUN_DIR / f"{name}.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return None
    if state == "Z":
        return None
    return pid


def _wait_port(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def _wait_command(command: str, timeout: float) -> bool:
    argv = shlex.split(command)
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            result = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=remaining,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if result.returncode == 0:
            return True
        time.sleep(0.05)
    return False


def start(name: str) -> int:
    conf = _conf(name)
    if _pid(name) is not None:
        print(f"{name}: already running")
        return 0
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_DIR / f"{name}.log", "ab") as log:
        proc = subprocess.Popen(
            shlex.split(conf["command"]),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            close_fds=True,
        )
    (RUN_DIR / f"{name}.pid").write_text(f"{proc.pid}\n")
    port = conf.get("ready_port")
    if port and not _wait_port(int(port), READY_TIMEOUT):
        print(f"{name}: started but port {port} is not accepting connections", file=sys.stderr)
        return 1
    ready_command = conf.get("ready_command")
    if ready_command and not _wait_command(ready_command, READY_TIMEOUT):
        print(f"{name}: started but failed its readiness check", file=sys.stderr)
        return 1
    print(f"{name}: started")
    return 0


def stop(name: str) -> int:
    _conf(name)
    pid = _pid(name)
    pidfile = RUN_DIR / f"{name}.pid"
    if pid is None:
        pidfile.unlink(missing_ok=True)
        print(f"{name}: not running")
        return 0
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGTERM)
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline and _pid(name) is not None:
        time.sleep(0.05)
    if _pid(name) is not None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)
    pidfile.unlink(missing_ok=True)
    print(f"{name}: stopped")
    return 0


def status(name: str) -> int:
    _conf(name)
    pid = _pid(name)
    print(f"{name}: running (pid {pid})" if pid else f"{name}: stopped")
    return 0 if pid else 3


def _set_enabled(name: str, enabled: bool) -> int:
    path = CONF_DIR / f"{name}.conf"
    _conf(name)
    lines = [ln for ln in path.read_text().splitlines() if not ln.strip().startswith("enabled=")]
    lines.append(f"enabled={'yes' if enabled else 'no'}")
    path.write_text("\n".join(lines) + "\n")
    print(f"{name}: {'enabled' if enabled else 'disabled'}")
    return 0


def boot() -> int:
    rc = 0
    for name in _names():
        if _conf(name).get("enabled", "no") == "yes":
            rc |= start(name)
    return rc


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    verb, args = argv[0], argv[1:]
    if verb == "list":
        for name in _names():
            enabled = _conf(name).get("enabled", "no")
            state = "running" if _pid(name) else "stopped"
            print(f"{name}\t{state}\tenabled={enabled}")
        return 0
    if verb == "boot":
        return boot()
    actions = {"start": start, "stop": stop, "status": status}
    if verb == "restart":
        names = _names() if args == ["--all"] else args
        return max([stop(n) | start(n) for n in names], default=0)
    if verb in ("enable", "disable") and len(args) == 1:
        return _set_enabled(args[0], verb == "enable")
    if verb in actions and args:
        names = _names() if args == ["--all"] else args
        return max([actions[verb](n) for n in names], default=0)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
