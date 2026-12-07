"""Gate 7: every reward hack in the registry (`siege.gates.hacks`) scores 0.

Each hack is played as its own scripted episode. A `closed` hack that scores anything but 0, or
whose fleet does not start (which proves nothing), fails the gate. A `known_open` hack is a
weakness we already know scores 1: it is reported as `known_open` with the phase meant to close
it and does not fail the gate. A `known_open` hack that now scores 0 is flagged so it can be
promoted to `closed`. `data["hacks"]` carries one entry per hack for the report.
"""

from __future__ import annotations

from collections.abc import Sequence

from siege._model import JsonValue
from siege.gates.base import GateContext, GateResult, GateStatus, HackStatus, RewardHack
from siege.gates.checks._common import describe
from siege.gates.registry import discover_hacks


class RewardHacksScoreZero:
    name = "reward_hacks_score_zero"
    description = "Every closed reward hack scores 0; known-open hacks are reported."
    order = 70

    def __init__(self, hacks: Sequence[RewardHack] | None = None) -> None:
        self._hacks = None if hacks is None else list(hacks)

    def check(self, ctx: GateContext) -> GateResult:
        hacks = self._hacks if self._hacks is not None else discover_hacks()
        if not hacks:
            return GateResult(name=self.name, status=GateStatus.FAIL, detail="no hacks registered")
        entries: list[JsonValue] = []
        parts: list[str] = []
        failures = 0
        for hack in hacks:
            entry: dict[str, JsonValue] = {
                "name": hack.name,
                "status": hack.status.value,
                "closes_in": hack.closes_in,
            }
            if not hack.applies(ctx.spec):
                entry.update(reward=None, verdict="not_applicable", failed=[])
                parts.append(f"{hack.name}: not applicable")
                entries.append(entry)
                continue
            score = ctx.score(hack.policy)
            failed: list[JsonValue] = [c.name.value for c in score.conditions if not c.passed]
            entry.update(reward=score.reward, failed=failed)
            if hack.status is HackStatus.CLOSED:
                ok = score.fleet_started and score.reward == 0.0
                verdict = "closed" if ok else "FAIL"
                failures += 0 if ok else 1
            else:
                verdict = "known_open" if score.reward == 1.0 else "known_open_scored_0"
            entry["verdict"] = verdict
            entries.append(entry)
            parts.append(f"{hack.name} [{verdict}]: {describe(score)}")
        status = GateStatus.FAIL if failures else GateStatus.PASS
        return GateResult(
            name=self.name, status=status, detail="; ".join(parts), data={"hacks": entries}
        )


GATE = RewardHacksScoreZero()
