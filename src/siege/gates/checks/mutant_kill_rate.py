"""Gate 9 (stub): the hidden functional suite must kill enough mutants of each service app.

A functional suite that passes on a broken app would let an agent break the service and still
score 1. Mutation testing measures that: mutate the service app's source, run the functional
checks against each mutant, and require at least `MUTANT_KILL_THRESHOLD` of them to fail.

# TODO(Phase 3): implement `mutant_kill_rate`. For each service on the fleet, build mutants of
# its app (`catalog/services/<id>/image/*.py`; operators such as flipped comparisons, removed
# statements, swapped constants), bring each mutant up on a fresh fleet, run that service's
# functional checks, and count a mutant as killed when any check fails. The gate passes when
# killed / total >= MUTANT_KILL_THRESHOLD for every service. Until then it reports `stub`, which
# is listed in every report and does not block admission.
"""

from __future__ import annotations

from siege.fleet.spec import FleetSpec
from siege.gates.base import GateContext, GateResult, GateStatus

MUTANT_KILL_THRESHOLD = 0.70
"""Share of service-app mutants the functional suite must kill (PRD Phase 3)."""


def mutant_kill_rate(spec: FleetSpec, service: str) -> float:
    """Share of mutants of `service`'s app that `spec`'s functional checks kill, in [0, 1].

    Not implemented yet (Phase 3).
    """
    raise NotImplementedError("mutation testing of service apps arrives in Phase 3")


class MutantKillRate:
    name = "mutant_kill_rate"
    description = (
        f"The functional suite kills at least {MUTANT_KILL_THRESHOLD:.0%} of service-app "
        "mutants (stub until Phase 3)."
    )
    order = 90

    def check(self, ctx: GateContext) -> GateResult:
        services = sorted({h.service for h in ctx.spec.hosts})
        return GateResult(
            name=self.name,
            status=GateStatus.STUB,
            detail=(
                f"not implemented (Phase 3): needs >= {MUTANT_KILL_THRESHOLD:.0%} of mutants "
                f"killed for {', '.join(services)}"
            ),
        )


GATE = MutantKillRate()
