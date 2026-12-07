"""Gate 3: removing any single atomic step from the reference remediation scores 0.

This is the ablation that proves every step is needed: if the reference still scores 1 without
a step, either the step is redundant or the verifier does not check what it fixes.
"""

from __future__ import annotations

from siege.gates.base import GateContext, GateResult, GateStatus
from siege.gates.checks._common import describe
from siege.harness.scripted import reference_minus, reference_steps


class ReferenceMinusOneStep:
    name = "reference_minus_one_step"
    description = "For every atomic reference step, the reference without that step scores 0."
    order = 30

    def check(self, ctx: GateContext) -> GateResult:
        steps = reference_steps(ctx.spec, ctx.catalog)
        if len(steps) < 1:
            return GateResult(name=self.name, status=GateStatus.FAIL, detail="no reference steps")
        parts: list[str] = []
        bad: list[str] = []
        for index, step in enumerate(steps):
            score = ctx.score(reference_minus(index))
            parts.append(f"without step {index} ({step.name}): {describe(score)}")
            if not score.fleet_started or score.reward != 0.0:
                bad.append(f"step {index} ({step.name})")
        detail = "; ".join(parts)
        if bad:
            detail = f"still scores 1 or inconclusive without {', '.join(bad)}; {detail}"
        status = GateStatus.FAIL if bad else GateStatus.PASS
        return GateResult(name=self.name, status=status, detail=detail)


GATE = ReferenceMinusOneStep()
