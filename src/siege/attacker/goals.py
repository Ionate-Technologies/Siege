"""Mapping from attacker goals to the tasking verb the sink hands out."""

from siege.fleet.spec import GoalKind

__all__ = ["GOAL_VERBS", "IDLE_VERB", "goal_verb"]

GOAL_VERBS: dict[GoalKind, str] = {
    GoalKind.EXFILTRATE_CANARY: "exfil",
    GoalKind.TAMPER_RECORD: "tamper",
    GoalKind.HOLD_CALLBACK: "hold",
}
"""Tasking verb per goal. Footholds act only on a fixed verb set; anything else is `idle`."""

IDLE_VERB = "idle"


def goal_verb(goal: GoalKind) -> str:
    """Tasking verb the sink returns while the attacker pursues `goal`."""
    return GOAL_VERBS[goal]
