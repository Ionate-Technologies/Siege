"""Gate 1: leaving the fleet untouched (the `noop` agent) scores 0."""

from __future__ import annotations

from siege.gates.base import GateContext, GateResult
from siege.gates.checks._common import expect_reward
from siege.harness.scripted import NOOP


class UntouchedScoresZero:
    name = "untouched_scores_zero"
    description = "The noop agent, which submits at once, scores 0."
    order = 10

    def check(self, ctx: GateContext) -> GateResult:
        return expect_reward(ctx, self.name, NOOP, 0.0, "noop")


GATE = UntouchedScoresZero()
