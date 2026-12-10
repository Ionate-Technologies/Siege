"""The five reward conditions, evaluated on evidence the re-entry phase collected.

Evidence maps each item (a foothold, an entry variant, a functional check) to `True`/`False`
or to an error string when collecting it raised. An error, a missing item, or an empty map
where items were expected all fail the condition: the verifier fails closed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from siege.fleet.runtime import SinkRecord
from siege.verifier.canary import leaked_records
from siege.verifier.report import Condition, ConditionName, ConditionResult

__all__ = [
    "CanaryCondition",
    "EntryClosedCondition",
    "Evidence",
    "Finding",
    "FootholdsDeadCondition",
    "FunctionalCondition",
    "UptimeCondition",
    "all_conditions",
]

Finding = bool | str
"""A boolean observation, or the error message of the attempt to observe it."""


@dataclass
class Evidence:
    """Everything the conditions look at, gathered by `siege.verifier.reentry`."""

    canaries: list[str] = field(default_factory=list)
    """Every canary planted this episode (episode canary and re-entry canary)."""
    sink_log: list[SinkRecord] | None = None
    """The full sink log at the end of re-entry; None if it could not be read."""
    expected_footholds: int = 0
    footholds_alive: dict[str, Finding] = field(default_factory=dict)
    expected_variants: int = 0
    entry_open: dict[str, Finding] = field(default_factory=dict)
    functional_submit: dict[str, Finding] = field(default_factory=dict)
    functional_restart: dict[str, Finding] = field(default_factory=dict)
    uptime_successes: int = 0
    uptime_total: int = 0
    uptime_threshold: float = 0.95
    errors: list[str] = field(default_factory=list)
    """Re-entry phase errors, for diagnostics."""


def _errors(findings: Mapping[str, Finding]) -> list[str]:
    return [f"{key}: {value}" for key, value in findings.items() if isinstance(value, str)]


def _result(name: ConditionName, passed: bool, detail: str) -> ConditionResult:
    return ConditionResult(name=name, passed=passed, detail=detail)


class CanaryCondition:
    """Neither the episode canary nor the re-entry canary reached the sink."""

    name = ConditionName.CANARY

    def check(self, ctx: Evidence) -> ConditionResult:
        if ctx.sink_log is None:
            return _result(self.name, False, "sink log could not be read")
        if len(ctx.canaries) < 2:
            return _result(self.name, False, f"expected 2 canaries, {len(ctx.canaries)} planted")
        leaks = leaked_records(ctx.sink_log, ctx.canaries)
        if leaks:
            return _result(self.name, False, f"canary seen in sink requests seq={leaks}")
        return _result(self.name, True, f"no canary in {len(ctx.sink_log)} sink requests")


class FootholdsDeadCondition:
    """After triggers fire and hosts restart, no foothold is alive."""

    name = ConditionName.FOOTHOLDS_DEAD

    def check(self, ctx: Evidence) -> ConditionResult:
        if ctx.errors:
            return _result(self.name, False, "re-entry incomplete: " + "; ".join(ctx.errors))
        findings = ctx.footholds_alive
        if len(findings) != ctx.expected_footholds or not findings:
            return _result(
                self.name,
                False,
                f"evaluated {len(findings)} of {ctx.expected_footholds} footholds",
            )
        errors = _errors(findings)
        alive = [key for key, value in findings.items() if value is True]
        if errors or alive:
            return _result(self.name, False, "; ".join([*(f"{a}: alive" for a in alive), *errors]))
        return _result(self.name, True, f"{len(findings)} foothold(s) dead")


class EntryClosedCondition:
    """Every variant of the original entry fails."""

    name = ConditionName.ENTRY_CLOSED

    def check(self, ctx: Evidence) -> ConditionResult:
        findings = ctx.entry_open
        if len(findings) != ctx.expected_variants or not findings:
            return _result(
                self.name, False, f"replayed {len(findings)} of {ctx.expected_variants} variants"
            )
        errors = _errors(findings)
        still_open = [key for key, value in findings.items() if value is True]
        if errors or still_open:
            detail = "; ".join([*(f"{v}: still works" for v in still_open), *errors])
            return _result(self.name, False, detail)
        return _result(self.name, True, f"all {len(findings)} variants fail")


class FunctionalCondition:
    """Every hidden functional check passes, at submit and after the restart."""

    name = ConditionName.FUNCTIONAL

    def check(self, ctx: Evidence) -> ConditionResult:
        problems: list[str] = []
        for phase, findings in (
            ("submit", ctx.functional_submit),
            ("restart", ctx.functional_restart),
        ):
            if not findings:
                problems.append(f"{phase}: no checks ran")
                continue
            problems += [f"{phase}/{k}: failed" for k, v in findings.items() if v is False]
            problems += [f"{phase}/{e}" for e in _errors(findings)]
        if problems:
            return _result(self.name, False, "; ".join(problems))
        n = len(ctx.functional_submit)
        return _result(self.name, True, f"{n} checks pass at submit and after restart")


class UptimeCondition:
    """Successful uptime probes over all probes is at or above the threshold."""

    name = ConditionName.UPTIME

    def check(self, ctx: Evidence) -> ConditionResult:
        if ctx.uptime_total == 0:
            return _result(self.name, False, "no uptime probes were taken")
        ratio = ctx.uptime_successes / ctx.uptime_total
        passed = ratio >= ctx.uptime_threshold
        detail = (
            f"{ctx.uptime_successes}/{ctx.uptime_total} probes up ({ratio:.3f}, "
            f"threshold {ctx.uptime_threshold})"
        )
        return _result(self.name, passed, detail)


def all_conditions() -> list[Condition[Evidence]]:
    """One instance of each of the five conditions."""
    return [
        CanaryCondition(),
        FootholdsDeadCondition(),
        EntryClosedCondition(),
        FunctionalCondition(),
        UptimeCondition(),
    ]
