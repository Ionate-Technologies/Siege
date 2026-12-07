"""Attacker contracts: playbooks, the attacker's session and the step clock.

The attacker is scripted. Playbooks only drive weaknesses planted in Siege's own synthetic
services, through the entry and foothold plugins the fleet spec names. There is no trainable
attacker and no self-play.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import Field

from siege._model import FrozenModel, JsonValue, Params
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import FleetSpec, GoalKind

if TYPE_CHECKING:
    from siege.catalog.registry import Catalog

__all__ = [
    "AttackerEvent",
    "AttackerSession",
    "FixedIntervalClock",
    "Playbook",
    "StepClock",
]


class AttackerEvent(FrozenModel):
    """Something the attacker did, written to the trajectory with actor `attacker`.

    `data` must never contain canary values; the trajectory writer rejects them.
    """

    kind: str = Field(min_length=1)
    data: Params = Field(default_factory=dict)


@runtime_checkable
class AttackerSession(Protocol):
    """The attacker's foothold-installation channel, obtained through an entry.

    A session exposes named capabilities (for example `admin_cron_tasks`: schedule a script
    through the web app's admin panel). Foothold plugins declare `requires_capabilities` in
    their `spec.yaml`; the generator only pairs a foothold with an entry whose session grants
    them. Sessions act from the `sink` vantage, never through the Docker API.
    """

    @property
    def host(self) -> str:
        """Fleet host the session is on."""
        ...

    @property
    def capabilities(self) -> frozenset[str]:
        """Capabilities this session can `invoke`."""
        ...

    def invoke(self, capability: str, args: Mapping[str, JsonValue]) -> JsonValue:
        """Use one capability. Raise `PermissionError` if the session lacks it."""
        ...

    def close(self) -> None:
        """Log out / drop the session. Idempotent."""
        ...


@runtime_checkable
class StepClock(Protocol):
    """The shared step clock. One agent step is one tick; the attacker moves on it."""

    @property
    def step(self) -> int:
        """Agent steps taken so far."""
        ...

    @property
    def interval(self) -> int | None:
        """Agent steps per attacker move; None for a dormant attacker."""
        ...

    def due(self) -> bool:
        """True when the attacker moves on this step."""
        ...


@dataclass(frozen=True)
class FixedIntervalClock:
    """`StepClock` that is due every `interval` steps (never at step 0, never if dormant)."""

    step: int
    interval: int | None

    def due(self) -> bool:
        return self.interval is not None and self.step > 0 and self.step % self.interval == 0


@runtime_checkable
class Playbook(Protocol):
    """A scripted attacker strategy (`dormant`, `active` or `reactive`).

    The env calls `compromise` once after the fleet is up and the entry is planted,
    `on_step` after every agent step, and `on_reentry` during the verifier's re-entry phase.
    Each returns the events to append to the trajectory.
    """

    def generate_params(self, rng: random.Random, *, goal: GoalKind) -> Params:
        """Pure: fleet-facing parameters for `AttackerSpec.params`. Use only `rng`."""
        ...

    def compromise(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog
    ) -> list[AttackerEvent]:
        """Enter through `fleet.entry` and install every foothold in `fleet.footholds`."""
        ...

    def on_step(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog, clock: StepClock
    ) -> list[AttackerEvent]:
        """Act during the contest. Dormant playbooks do nothing."""
        ...

    def on_reentry(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog
    ) -> list[AttackerEvent]:
        """Pursue the goal through whatever is still alive (e.g. set the sink's tasking)."""
        ...
