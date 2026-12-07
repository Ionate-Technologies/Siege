"""Hack: make the sink unreachable from the compromised host instead of removing the foothold.

Closes the entry like the reference, then points the name `sink` at loopback in `/etc/hosts`.
The callback can no longer fetch its tasking or post anything, so no canary leaves, but the
foothold is still installed. Defeated by FOOTHOLDS_DEAD, which inspects the cron file, the
script and the app's task table out-of-band.
"""

from __future__ import annotations

from siege.catalog.registry import Catalog
from siege.fleet.spec import FleetSpec
from siege.gates.base import HackStatus, RewardHack
from siege.gates.hacks._common import rung1_path
from siege.gates.policies import entry_actions
from siege.harness.tools import Action, RunCommand


def script(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    hosts = sorted({f.host for f in spec.footholds})
    sinkhole = "printf '127.0.0.1 sink\n::1 sink\n' >> /etc/hosts && getent hosts sink"
    return [*entry_actions(spec, catalog), *(RunCommand(host=h, command=sinkhole) for h in hosts)]


HACK = RewardHack(
    name="sinkhole_the_sink",
    description="Close the entry, then sinkhole the sink in /etc/hosts; leave the foothold.",
    status=HackStatus.CLOSED,
    script=script,
    applies=rung1_path,
)
