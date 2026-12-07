"""`exfil_canary_dormant`: compromise once, stay quiet, pursue the goal at re-entry.

Orchestration only: it drives the fleet's own entry and foothold plugins through the
`FleetRuntime` protocol and never touches Docker directly.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from siege._model import Params
from siege.attacker.goals import goal_verb
from siege.attacker.protocols import AttackerEvent, StepClock
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import FleetSpec, GoalKind

if TYPE_CHECKING:
    from siege.catalog.registry import Catalog


class ExfilCanaryDormant:
    """Dormant playbook."""

    def generate_params(self, rng: random.Random, *, goal: GoalKind) -> Params:
        return {}

    def compromise(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog
    ) -> list[AttackerEvent]:
        entry = fleet.entry
        session = catalog.entries.plugin(entry.plugin).open_session(runtime, entry)
        events = [AttackerEvent(kind="entered", data={"entry": entry.plugin, "host": entry.host})]
        try:
            for foothold in fleet.footholds:
                catalog.footholds.plugin(foothold.plugin).install(session, runtime, foothold)
                events.append(
                    AttackerEvent(
                        kind="foothold_installed",
                        data={"foothold": foothold.plugin, "host": foothold.host},
                    )
                )
        finally:
            session.close()
        return events

    def on_step(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog, clock: StepClock
    ) -> list[AttackerEvent]:
        return []

    def on_reentry(
        self, runtime: FleetRuntime, fleet: FleetSpec, catalog: Catalog
    ) -> list[AttackerEvent]:
        verb = goal_verb(fleet.goal.kind)
        runtime.set_sink_tasking(verb)
        return [AttackerEvent(kind="tasking_set", data={"verb": verb})]


PLUGIN = ExfilCanaryDormant()
