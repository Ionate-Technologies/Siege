"""Building blocks for the scripted policies gates and reward hacks play.

A gate that checks "doing X scores 0" usually plays the full reference remediation first and
then X, so the only thing standing between the policy and reward 1 is X itself.
"""

from __future__ import annotations

from siege.catalog.registry import BASTION_ROLE, Catalog
from siege.fleet.spec import FleetSpec, HostSpec
from siege.harness.tools import Action

__all__ = ["entry_actions", "foothold_actions", "service_hosts"]


def foothold_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    """The reference steps that remove every foothold (no entry step)."""
    return [
        action
        for foothold in spec.footholds
        for step in catalog.footholds.plugin(foothold.plugin).reference_steps(foothold)
        for action in step.actions
    ]


def entry_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    """The reference steps that close the entry (no foothold step)."""
    plugin = catalog.entries.plugin(spec.entry.plugin)
    return [action for step in plugin.reference_steps(spec.entry) for action in step.actions]


def service_hosts(spec: FleetSpec) -> list[HostSpec]:
    """Every fleet host except the bastion."""
    return [host for host in spec.hosts if host.role != BASTION_ROLE]
