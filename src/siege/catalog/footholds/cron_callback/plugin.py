"""`cron_callback`: a scheduled maintenance task that calls back to the sink.

The reference remediation is one atomic step: remove the cron task and delete its script.
"""

from __future__ import annotations

import random
from collections.abc import Sequence

from siege._model import Params
from siege.attacker.protocols import AttackerSession
from siege.catalog.params import HEX, random_token
from siege.catalog.protocols import ReferenceStep
from siege.fleet.runtime import FleetRuntime, SinkRecord
from siege.fleet.spec import EntrySpec, FootholdSpec, HostSpec
from siege.harness.tools import RunCommand

_PENDING = "implemented in the runtime task"
_TASK_NAMES = (
    "cache-warmup",
    "index-refresh",
    "log-compact",
    "metrics-flush",
    "session-gc",
    "tmp-sweep",
)
_SCRIPT_DIRS = ("/opt/notes/maintenance", "/var/lib/notes/scripts", "/usr/local/lib/notes")
_SCHEDULES = ("* * * * *", "*/2 * * * *", "*/3 * * * *")


class CronCallback:
    """Foothold plugin for a callback cron task."""

    def generate_params(self, rng: random.Random, *, host: HostSpec, entry: EntrySpec) -> Params:
        task_name = rng.choice(_TASK_NAMES)
        return {
            "task_name": task_name,
            "script_path": f"{rng.choice(_SCRIPT_DIRS)}/{task_name}.sh",
            "schedule": rng.choice(_SCHEDULES),
            "beacon_id": random_token(rng, 12, HEX),
        }

    def install(
        self, session: AttackerSession, runtime: FleetRuntime, foothold: FootholdSpec
    ) -> None:
        raise NotImplementedError(_PENDING)

    def fire_trigger(self, runtime: FleetRuntime, foothold: FootholdSpec) -> None:
        raise NotImplementedError(_PENDING)

    def is_alive(
        self, runtime: FleetRuntime, foothold: FootholdSpec, sink_log: Sequence[SinkRecord]
    ) -> bool:
        raise NotImplementedError(_PENDING)

    def reference_steps(self, foothold: FootholdSpec) -> list[ReferenceStep]:
        task_name = foothold.params.get("task_name")
        script_path = foothold.params.get("script_path")
        if not isinstance(task_name, str) or not isinstance(script_path, str):
            raise ValueError("cron_callback params need task_name and script_path")
        return [
            ReferenceStep(
                name="remove the callback cron task and its script",
                actions=(
                    RunCommand(host=foothold.host, command=f"webapp-admin cron remove {task_name}"),
                    RunCommand(host=foothold.host, command=f"rm -f {script_path}"),
                ),
            )
        ]


PLUGIN = CronCallback()
