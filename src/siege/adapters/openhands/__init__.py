"""OpenHands adapter (stub).

TODO (PRD Phase 4): run an OpenHands agent as the defender. The agent's tools must map to the
four harness actions (RunCommand, ReadFile, WriteFile, Submit), each costing one step, with
output truncated by the harness. Nothing else in the fleet may be exposed to the agent.

External API details have not been checked yet and are deliberately not assumed here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from siege.env import SiegeEnv
    from siege.harness.scripted import EpisodeOutcome
    from siege.rungs import RungConfig


def run_openhands_episode(
    env: SiegeEnv, seed: int, rung: int | RungConfig, out: Path | None = None
) -> EpisodeOutcome:
    """Run one episode with an OpenHands agent and return its outcome.

    Mirrors ``siege.harness.scripted.run_episode``: ``out`` is the trajectory file to write
    (None writes none) and the outcome carries the verifier's ``ScoreReport``.
    TODO (PRD Phase 4): implement; each agent tool call becomes one ``Action`` fed to
    ``env.step``.
    """
    raise NotImplementedError("OpenHands adapter is not implemented (PRD Phase 4)")
