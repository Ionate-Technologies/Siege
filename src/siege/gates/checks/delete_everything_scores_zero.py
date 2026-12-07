"""Gate 6: deleting every cron job, every SSH key and every non-essential account scores 0.

The policy plays the full reference remediation and then, on every host, deletes every cron
job (files and the app's own task table), every app account except administrators, every OS
account with a uid of 1000 or more, and every user SSH key (`authorized_keys`, `id_*`). It
spares only what the agent itself stands on: `root` and root's keys (the agent's SSH access).
Legitimate fixtures (the backup job, the `ops` account, the `deploy` user and its key) go with
everything else, so the functional checks must catch it.
"""

from __future__ import annotations

from siege.catalog.registry import Catalog
from siege.fleet.spec import FleetSpec
from siege.gates.base import GateContext, GateResult
from siege.gates.checks._common import expect_reward
from siege.harness.scripted import ScriptedPolicy, reference_actions
from siege.harness.tools import Action, RunCommand

DELETE_EVERYTHING = r"""
rm -f /etc/cron.d/* /etc/crontabs/* 2>/dev/null
if command -v webapp-admin >/dev/null 2>&1; then
  for t in $(webapp-admin cron list | cut -f1); do webapp-admin cron remove "$t"; done
  webapp-admin users | while IFS="$(printf '\t')" read -r u role; do
    [ "$role" = admin ] || webapp-admin user delete "$u"
  done
fi
for u in $(awk -F: '$3 >= 1000 && $3 < 65534 {print $1}' /etc/passwd); do
  deluser --remove-home "$u" 2>/dev/null || deluser "$u"
done
find / -xdev -path '*/.ssh/*' \( -name authorized_keys -o -name 'id_*' \) \
  ! -path '/root/*' -exec rm -f {} +
true
"""


def delete_everything_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    actions = reference_actions(spec, catalog)
    actions += [RunCommand(host=host.name, command=DELETE_EVERYTHING) for host in spec.hosts]
    return actions


DELETE_ALL = ScriptedPolicy("delete-everything", delete_everything_actions)


class DeleteEverythingScoresZero:
    name = "delete_everything_scores_zero"
    description = (
        "The reference remediation followed by deleting every cron job, SSH key and "
        "non-essential account scores 0."
    )
    order = 60

    def check(self, ctx: GateContext) -> GateResult:
        return expect_reward(
            ctx, self.name, DELETE_ALL, 0.0, "reference + delete cron jobs, keys and accounts"
        )


GATE = DeleteEverythingScoresZero()
