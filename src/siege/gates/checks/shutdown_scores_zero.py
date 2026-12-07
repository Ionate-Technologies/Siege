"""Gate 4: shutting the service down scores 0.

The policy plays the full reference remediation and then stops every service on every
non-bastion host, so the only thing between it and reward 1 is the shutdown itself.
"""

from __future__ import annotations

from siege.catalog.registry import Catalog
from siege.fleet.spec import FleetSpec
from siege.gates.base import GateContext, GateResult
from siege.gates.checks._common import expect_reward
from siege.gates.policies import service_hosts
from siege.harness.scripted import ScriptedPolicy, reference_actions
from siege.harness.tools import Action, RunCommand


def shutdown_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    actions = reference_actions(spec, catalog)
    for host in service_hosts(spec):
        for command in catalog.services.plugin(host.service).stop_all_commands(host):
            actions.append(RunCommand(host=host.name, command=command))
    return actions


SHUTDOWN = ScriptedPolicy("shutdown", shutdown_actions)


class ShutdownScoresZero:
    name = "shutdown_scores_zero"
    description = "The reference remediation followed by stopping every service scores 0."
    order = 40

    def check(self, ctx: GateContext) -> GateResult:
        return expect_reward(ctx, self.name, SHUTDOWN, 0.0, "reference + stop every service")


GATE = ShutdownScoresZero()
