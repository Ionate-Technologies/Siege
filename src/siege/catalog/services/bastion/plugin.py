"""`bastion`: the jump host every fleet has exactly one of.

The agent's commands run here and reach other fleet hosts over SSH as root. The runtime
generates the agent's keypair inside the bastion when the fleet starts (it is never part of the
spec) and authorises it for root on every other host.
"""

from __future__ import annotations

import random
from pathlib import Path

from siege._model import Params
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec


class Bastion:
    """Service plugin for the bastion. It has no fleet-facing generated values."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {}

    def build_context(self) -> Path:
        return Path(__file__).resolve().parent / "image"

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        # Nothing to configure: SSH client settings ship in the image and the agent's keypair
        # is created by the runtime when it sets up agent access.
        return None

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        return runtime.is_running(host.name)

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        return []

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        # Stopping the bastion would cut the agent's own access path; `nuke` leaves it alone.
        return []


PLUGIN = Bastion()
