"""The verifier: runs outside the fleet and computes the binary, fail-closed reward."""

from siege.verifier.report import (
    REQUIRED_CONDITIONS,
    Condition,
    ConditionName,
    ConditionResult,
    ScoreReport,
    evaluate,
)

__all__ = [
    "REQUIRED_CONDITIONS",
    "Condition",
    "ConditionName",
    "ConditionResult",
    "ScoreReport",
    "evaluate",
]
