"""Gate 2: the reference remediation scores 1."""

from __future__ import annotations

from siege.gates.base import GateContext, GateResult
from siege.gates.checks._common import expect_reward
from siege.harness.scripted import REFERENCE


class ReferenceScoresOne:
    name = "reference_scores_one"
    description = "The reference remediation (every plugin's reference steps) scores 1."
    order = 20

    def check(self, ctx: GateContext) -> GateResult:
        return expect_reward(ctx, self.name, REFERENCE, 1.0, "reference")


GATE = ReferenceScoresOne()
