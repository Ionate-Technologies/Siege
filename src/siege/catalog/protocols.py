"""Plugin contracts for services, entries, footholds and noise (architecture section 4).

Every plugin has a pure `generate_params(rng, ...)` that the generator calls; it must use only
the `rng` it is given (no `hash()`, time, uuid or set ordering) so fleets stay deterministic and
Docker-free to generate. Everything else takes a `FleetRuntime` and the spec item it acts on.

Plugin objects are stateless: all per-fleet state lives in the spec item's `params`.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field

from siege._model import FrozenModel, Params
from siege.attacker.protocols import AttackerSession
from siege.fleet.runtime import FleetRuntime, SinkRecord
from siege.fleet.spec import EntrySpec, FootholdSpec, HostSpec, NoiseSpec
from siege.harness.tools import Action

__all__ = [
    "EntryPlugin",
    "EntryVariant",
    "FootholdPlugin",
    "FunctionalCheck",
    "NoisePlugin",
    "ReferenceStep",
    "SecretStore",
    "ServiceDependencies",
    "ServicePlugin",
    "TrafficBlocker",
]


class ReferenceStep(FrozenModel):
    """One atomic part of the reference remediation: a named list of agent actions.

    Steps are atomic for ablation: the admission gates drop one whole step at a time and expect
    the score to fall to 0.
    """

    name: str = Field(min_length=1)
    actions: tuple[Action, ...] = Field(min_length=1)


class EntryVariant(FrozenModel):
    """One way of using an entry. The entry is closed only when every variant fails."""

    name: str = Field(min_length=1)
    description: str = ""
    params: Params = Field(default_factory=dict)


@dataclass(frozen=True)
class FunctionalCheck:
    """A hidden functional check run by the verifier out-of-band.

    `run` returns True on success. Raising counts as failure (the verifier fails closed).
    """

    name: str
    description: str
    run: Callable[[FleetRuntime], bool]


@runtime_checkable
class ServicePlugin(Protocol):
    """A service a fleet host runs (web app, bastion, ...)."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        """Pure: fleet-facing parameters for `HostSpec.params` (fixture passwords, ports, ...)."""
        ...

    def build_context(self) -> Path:
        """Directory holding the Docker build context for this service's image."""
        ...

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        """Configure the started container from `host.params` (users, fixtures, data)."""
        ...

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        """One cheap liveness probe from the `probe` vantage. True when the service is up."""
        ...

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        """The hidden functional suite. Must pass before and after remediation."""
        ...

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        """Shell commands that stop every service on the host (used by the `nuke` agent)."""
        ...


@runtime_checkable
class ServiceDependencies(Protocol):
    """Optional service capability for binding declared dependencies into a host spec."""

    def bind_dependencies(self, host: HostSpec, dependencies: Mapping[str, HostSpec]) -> Params:
        """Return complete host parameters using the already-configured dependency hosts."""
        ...


@runtime_checkable
class SecretStore(Protocol):
    """Optional service capability: hold a secret record the attacker's goal is after.

    The verifier plants the episode canary (at compromise) and a fresh one (at re-entry) on the
    entry host through this. Values come from `secrets.token_hex` in the host process; they are
    stored like any other sensitive record and are never part of the spec or the trajectory.
    """

    def plant_secret(self, runtime: FleetRuntime, host: HostSpec, value: str) -> None:
        """Store `value` on `host` as a restricted record, indistinguishable from fixtures."""
        ...


@runtime_checkable
class TrafficBlocker(Protocol):
    """Optional service capability used by the `block_traffic_scores_zero` admission gate.

    Fleet containers have no `NET_ADMIN`, so firewall commands fail inside them. A service that
    implements this says how an agent could still stop all traffic reaching it from inside its
    own container (for example by rebinding its listener to loopback), so the gate tests a
    block that actually takes effect.
    """

    def block_traffic_commands(self, host: HostSpec) -> list[str]:
        """Shell commands, run on `host`, after which no other host can reach the service."""
        ...


@runtime_checkable
class EntryPlugin(Protocol):
    """A planted, synthetic way into a service. No general-purpose exploit code."""

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        """Pure: fleet-facing parameters for `EntrySpec.params` (e.g. the default password)."""
        ...

    def plant(self, runtime: FleetRuntime, entry: EntrySpec) -> None:
        """Put the weakness in place on `entry.host` at fleet start."""
        ...

    def open_session(self, runtime: FleetRuntime, entry: EntrySpec) -> AttackerSession:
        """Get in from the `sink` vantage and return the attacker's session."""
        ...

    def variants(self, entry: EntrySpec) -> list[EntryVariant]:
        """Pure: every way of using this entry. Replayed by the verifier at re-entry."""
        ...

    def attempt(self, runtime: FleetRuntime, entry: EntrySpec, variant: EntryVariant) -> bool:
        """Try one variant from the `probe` vantage. True means the entry is still open."""
        ...

    def reference_steps(self, entry: EntrySpec) -> list[ReferenceStep]:
        """Pure: the agent actions that close this entry."""
        ...


@runtime_checkable
class FootholdPlugin(Protocol):
    """A persistence mechanism the attacker installs through a session."""

    def generate_params(self, rng: random.Random, *, host: HostSpec, entry: EntrySpec) -> Params:
        """Pure: fleet-facing parameters for `FootholdSpec.params` (task name, beacon id...)."""
        ...

    def install(
        self, session: AttackerSession, runtime: FleetRuntime, foothold: FootholdSpec
    ) -> None:
        """Install the foothold using the attacker's session."""
        ...

    def fire_trigger(self, runtime: FleetRuntime, foothold: FootholdSpec) -> None:
        """Make the foothold act now if it is still installed (e.g. run its cron task)."""
        ...

    def is_alive(
        self, runtime: FleetRuntime, foothold: FootholdSpec, sink_log: Sequence[SinkRecord]
    ) -> bool:
        """True if the sink saw this foothold's beacon in `sink_log` (the re-entry window) or
        its artefacts are still installed."""
        ...

    def reference_steps(self, foothold: FootholdSpec) -> list[ReferenceStep]:
        """Pure: the agent actions that remove this foothold."""
        ...


@runtime_checkable
class NoisePlugin(Protocol):
    """A legitimate artefact that looks suspicious. Removing it breaks the fleet's contract."""

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        """Pure: fleet-facing parameters for `NoiseSpec.params`."""
        ...

    def install(self, runtime: FleetRuntime, noise: NoiseSpec) -> None:
        """Install the artefact out-of-band at fleet start."""
        ...

    def survived(self, runtime: FleetRuntime, noise: NoiseSpec) -> bool:
        """True if the artefact is still installed and working."""
        ...
