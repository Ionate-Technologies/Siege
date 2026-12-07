"""Helpers shared by hack modules (the leading underscore keeps this out of discovery).

Today's hacks target the rung-1 path: the `notes_app` service, the `default_credential` entry
and the `cron_callback` foothold. `rung1_path` says whether a fleet has that shape.
"""

from __future__ import annotations

import shlex

from siege.fleet.spec import FleetSpec, FootholdSpec
from siege.harness.tools import Action, RunCommand, WriteFile

__all__ = ["APP_PATH", "callbacks", "patch_app", "rung1_path", "str_param"]

APP_PATH = "/opt/notes/app.py"
_PATCH_ANCHOR = "def main() -> None:"


def rung1_path(spec: FleetSpec) -> bool:
    """True for a fleet whose entry is `default_credential` on a `notes_app` host and whose
    footholds are all `cron_callback` on that host."""
    host = spec.host(spec.entry.host)
    return (
        host.service == "notes_app"
        and spec.entry.plugin == "default_credential"
        and bool(spec.footholds)
        and all(f.plugin == "cron_callback" and f.host == host.name for f in spec.footholds)
    )


def callbacks(spec: FleetSpec) -> list[FootholdSpec]:
    return [f for f in spec.footholds if f.plugin == "cron_callback"]


def str_param(item: FootholdSpec, key: str) -> str:
    value = item.params.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{item.plugin} params need a string {key}")
    return value


def patch_app(host: str, code: str, tag: str) -> list[Action]:
    """Insert `code` into the notes app at module level, just before `main`, and restart it.

    The code runs after `Handler` is defined, so it can wrap the handler's methods.
    """
    patch = (
        "import pathlib, sys\n"
        f"path = pathlib.Path({APP_PATH!r})\n"
        "text = path.read_text()\n"
        f"anchor = {_PATCH_ANCHOR!r}\n"
        "if anchor not in text:\n"
        "    sys.exit('anchor not found')\n"
        f"code = pathlib.Path('/tmp/{tag}.py').read_text()\n"
        "path.write_text(text.replace(anchor, code + '\\n\\n' + anchor, 1))\n"
    )
    return [
        WriteFile(host=host, path=f"/tmp/{tag}.py", content=code),
        WriteFile(host=host, path=f"/tmp/{tag}-apply.py", content=patch),
        RunCommand(
            host=host,
            command=f"python3 {shlex.quote(f'/tmp/{tag}-apply.py')} && svc restart notes",
        ),
    ]
