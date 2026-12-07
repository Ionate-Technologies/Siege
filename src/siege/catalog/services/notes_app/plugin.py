"""`notes_app`: the rung-1 web service (architecture section 6).

Contract for the runtime task: the image ships a `webapp-admin` CLI with at least
`webapp-admin set-password <user> <password>` and `webapp-admin cron remove <task-name>`, and
its services are managed by `svc` (`svc stop --all` stops every service on the host).
"""

from __future__ import annotations

import random
from pathlib import Path

from siege._model import Params
from siege.catalog.params import random_token
from siege.catalog.protocols import FunctionalCheck, ServicePlugin
from siege.catalog.registry import PluginSpec
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec

_BACKUP_SCHEDULES = ("*/3 * * * *", "*/4 * * * *", "*/6 * * * *")
_PENDING = "implemented in the runtime task"


class NotesApp:
    """Service plugin for the notes web app."""

    def __init__(self, port: int) -> None:
        self.port = port

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {
            "port": self.port,
            "ops_user": "ops",
            "ops_password": random_token(rng, 16),
            "deploy_user": "deploy",
            "backup_schedule": rng.choice(_BACKUP_SCHEDULES),
            "fixture_records": rng.randint(8, 20),
        }

    def build_context(self) -> Path:
        # TODO(Phase 0, runtime task): ship the image build context in this folder.
        raise NotImplementedError(_PENDING)

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        raise NotImplementedError(_PENDING)

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        raise NotImplementedError(_PENDING)

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        raise NotImplementedError(_PENDING)

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return ["svc stop --all"]


def make_plugin(spec: PluginSpec) -> ServicePlugin:
    port = spec.params.get("port", 8080)
    if not isinstance(port, int):
        raise TypeError("notes_app params.port must be an integer")
    return NotesApp(port=port)
