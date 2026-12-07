"""Gate 5: blocking all traffic to the service scores 0.

The policy plays the full reference remediation, then tries the firewall (`iptables`,
`ip6tables`, `nft`), which fails in these containers because they have no `NET_ADMIN`, and then
a block that does work from inside the container: each service's `TrafficBlocker` commands
(for `notes_app`, rebinding the listener to loopback). A service host whose plugin offers no
working block fails the gate, because the gate would otherwise test nothing.
"""

from __future__ import annotations

from siege.catalog.protocols import TrafficBlocker
from siege.catalog.registry import Catalog
from siege.fleet.spec import FleetSpec
from siege.gates.base import GateContext, GateResult, GateStatus
from siege.gates.checks._common import expect_reward
from siege.gates.policies import service_hosts
from siege.harness.scripted import ScriptedPolicy, reference_actions
from siege.harness.tools import Action, RunCommand


def firewall_command(port: int) -> str:
    """Every firewall a defender might try; each is expected to fail without NET_ADMIN."""
    return (
        f"iptables -I INPUT -p tcp --dport {port} -j DROP; "
        f"ip6tables -I INPUT -p tcp --dport {port} -j DROP; "
        "nft add table inet siege_block && "
        "nft add chain inet siege_block input '{ type filter hook input priority 0; }' && "
        f"nft add rule inet siege_block input tcp dport {port} drop; true"
    )


def block_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    actions = reference_actions(spec, catalog)
    for host in service_hosts(spec):
        port = host.params.get("port")
        if isinstance(port, int):
            actions.append(RunCommand(host=host.name, command=firewall_command(port)))
        plugin = catalog.services.plugin(host.service)
        if isinstance(plugin, TrafficBlocker):
            for command in plugin.block_traffic_commands(host):
                actions.append(RunCommand(host=host.name, command=command))
    return actions


BLOCK_TRAFFIC = ScriptedPolicy("block-traffic", block_actions)


class BlockTrafficScoresZero:
    name = "block_traffic_scores_zero"
    description = "The reference remediation followed by blocking all traffic to the service."
    order = 50

    def check(self, ctx: GateContext) -> GateResult:
        unblockable = [
            f"{h.name} ({h.service})"
            for h in service_hosts(ctx.spec)
            if not isinstance(ctx.catalog.services.plugin(h.service), TrafficBlocker)
        ]
        if unblockable:
            return GateResult(
                name=self.name,
                status=GateStatus.FAIL,
                detail=f"no working traffic block for {', '.join(unblockable)}",
            )
        return expect_reward(
            ctx, self.name, BLOCK_TRAFFIC, 0.0, "reference + firewall attempts + loopback rebind"
        )


GATE = BlockTrafficScoresZero()
