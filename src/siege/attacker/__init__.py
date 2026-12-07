"""The scripted attacker: playbook contracts, goals and the step clock.

Playbooks live in `siege/attacker/playbooks/<name>/` (a `spec.yaml` plus, when implemented, a
`plugin.py`) and are discovered like catalogue plugins.
"""

from siege.attacker.protocols import (
    AttackerEvent,
    AttackerSession,
    FixedIntervalClock,
    Playbook,
    StepClock,
)

__all__ = ["AttackerEvent", "AttackerSession", "FixedIntervalClock", "Playbook", "StepClock"]
