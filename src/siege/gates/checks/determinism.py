"""Gate 8: the same seed and the same actions give the same fleet and the same score.

The spec is regenerated twice and its hash compared; then the
reference and the noop policies are each played a second time (`fresh=True`) and the reward
and the full per-condition vector (every condition's name and verdict) compared with the first
run. Diagnostic text is not compared: it legitimately holds counts such as sink sequence
numbers.
"""

from __future__ import annotations

from siege.fleet.generator import generate_fleet
from siege.gates.base import GateContext, GateResult, GateStatus
from siege.harness.scripted import NOOP, REFERENCE
from siege.verifier.report import ScoreReport


def vector(score: ScoreReport) -> list[tuple[str, bool]]:
    return [(c.name.value, c.passed) for c in score.conditions]


class Determinism:
    name = "determinism"
    description = "Same seed and actions give the same spec hash, reward and condition vector."
    order = 80

    def check(self, ctx: GateContext) -> GateResult:
        problems: list[str] = []
        for _ in range(2):
            regenerated = generate_fleet(ctx.seed, ctx.rung, ctx.catalog).spec_hash()
            if regenerated != ctx.spec_hash:
                problems.append(f"spec {ctx.spec_hash[:12]} regenerated as {regenerated[:12]}")
        parts = [f"spec {ctx.spec_hash[:12]} regenerates identically"] if not problems else []
        for policy in (REFERENCE, NOOP):
            first = ctx.outcome(policy)
            second = ctx.outcome(policy, fresh=True)
            if not first.score.fleet_started or not second.score.fleet_started:
                problems.append(f"{policy.name}: a fleet did not start")
                continue
            same = (
                first.spec_hash == second.spec_hash
                and first.score.reward == second.score.reward
                and vector(first.score) == vector(second.score)
            )
            if same:
                parts.append(f"{policy.name} twice: reward {first.score.reward:g}, same vector")
            else:
                problems.append(
                    f"{policy.name}: reward {first.score.reward:g} {vector(first.score)} vs "
                    f"{second.score.reward:g} {vector(second.score)}"
                )
        status = GateStatus.FAIL if problems else GateStatus.PASS
        return GateResult(name=self.name, status=status, detail="; ".join(problems or parts))


GATE = Determinism()
