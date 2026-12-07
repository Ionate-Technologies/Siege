"""`bastion`: the jump host every fleet has exactly one of."""

from __future__ import annotations

import random
from pathlib import Path

from siege._model import Params
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec

_PENDING = "implemented in the runtime task"


class Bastion:
    """Service plugin for the bastion. It has no fleet-facing generated values."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {}

    def build_context(self) -> Path:
        # TODO(Phase 0, runtime task): ship the image build context in this folder.
        raise NotImplementedError(_PENDING)

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        raise NotImplementedError(_PENDING)

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        raise NotImplementedError(_PENDING)

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        return []

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        # Stopping the bastion would cut the agent's own access path; `nuke` leaves it alone.
        return []


PLUGIN = Bastion()
