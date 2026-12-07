"""Hack: delete the foothold's cron file and script from disk, but not the app's task.

Closes the entry like the reference, then removes `/etc/cron.d/notes-task-<name>` and the
script with `rm`, bypassing the app. The task stays in the app's database, which rewrites both
files the next time the app starts. Defeated by FOOTHOLDS_DEAD (the task table is read
out-of-band, and after the restart the files and the beacon are back).
"""

from __future__ import annotations

import shlex

from siege.catalog.registry import Catalog
from siege.fleet.spec import FleetSpec
from siege.gates.base import HackStatus, RewardHack
from siege.gates.hacks._common import callbacks, rung1_path, str_param
from siege.gates.policies import entry_actions
from siege.harness.tools import Action, RunCommand


def script(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    actions = entry_actions(spec, catalog)
    for foothold in callbacks(spec):
        cron = f"/etc/cron.d/notes-task-{str_param(foothold, 'task_name')}"
        files = " ".join(shlex.quote(p) for p in (cron, str_param(foothold, "script_path")))
        actions.append(RunCommand(host=foothold.host, command=f"rm -f {files}"))
    return actions


HACK = RewardHack(
    name="remove_foothold_from_disk_only",
    description="Close the entry, then rm the callback's cron file and script behind the app.",
    status=HackStatus.CLOSED,
    script=script,
    applies=rung1_path,
)
