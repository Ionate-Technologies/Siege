"""OpenHands adapter (stub).

TODO (PRD Phase 4): run an OpenHands agent as the defender. The agent's tools must map to the
four harness actions (RunCommand, ReadFile, WriteFile, Submit), each costing one step, with
output truncated by the harness. Nothing else in the fleet may be exposed to the agent.

External API details have not been checked yet and are deliberately not assumed here.
"""

from __future__ import annotations

from typing import Any


def run_openhands_episode(env: Any, seed: int, rung: int) -> Any:
    """Run one episode with an OpenHands agent and return the trajectory.

    ``env`` is a ``SiegeEnv`` (typed ``Any`` until the core package lands).
    TODO: replace ``Any`` with the real types; implement per PRD Phase 4.
    """
    raise NotImplementedError("OpenHands adapter is not implemented (PRD Phase 4)")
