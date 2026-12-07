"""Scripted agents and the episode runner.

A scripted agent plays a fixed list of actions and then submits. Policies are built from the
fleet spec, so the same policy works on any seed:

- `reference`: every plugin's `reference_steps` (footholds first, then the entry), then submit.
- `noop`: submits at once.
- `nuke`: stops every service on every host, then submits.

`run_episode` plays one episode with any `AgentFactory` and returns an `EpisodeOutcome` holding
the `ScoreReport`. Admission gates use it with custom action lists, for example
`reference_minus(i)` (the reference with atomic step `i` removed) or
`ScriptedPolicy("my-hack", lambda spec, catalog: [...])`.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

from siege._model import FrozenModel
from siege.catalog.protocols import ReferenceStep
from siege.catalog.registry import Catalog
from siege.env import SiegeEnv
from siege.fleet.spec import FleetSpec
from siege.harness.agent import Agent
from siege.harness.tools import Action, Observation, RunCommand, Submit
from siege.rungs import RungConfig
from siege.verifier.report import ScoreReport

__all__ = [
    "NOOP",
    "NUKE",
    "REFERENCE",
    "SCRIPTED_POLICIES",
    "ActionScript",
    "AgentFactory",
    "EpisodeOutcome",
    "ScriptedAgent",
    "ScriptedPolicy",
    "nuke_actions",
    "reference_actions",
    "reference_minus",
    "reference_steps",
    "run_episode",
    "trajectory_path",
]

AgentFactory = Callable[[FleetSpec, Catalog], Agent]
"""Builds the agent for one episode once the fleet spec is known."""
ActionScript = Callable[[FleetSpec, Catalog], Sequence[Action]]
"""The fixed actions a scripted agent plays on a given fleet."""


def reference_steps(spec: FleetSpec, catalog: Catalog) -> list[ReferenceStep]:
    """The reference remediation as atomic steps: each foothold's steps, then the entry's."""
    steps: list[ReferenceStep] = []
    for foothold in spec.footholds:
        steps += catalog.footholds.plugin(foothold.plugin).reference_steps(foothold)
    steps += catalog.entries.plugin(spec.entry.plugin).reference_steps(spec.entry)
    return steps


def reference_actions(
    spec: FleetSpec, catalog: Catalog, *, skip: Collection[int] = ()
) -> list[Action]:
    """The reference actions, leaving out the atomic steps whose indices are in `skip`."""
    return [
        action
        for index, step in enumerate(reference_steps(spec, catalog))
        if index not in skip
        for action in step.actions
    ]


def nuke_actions(spec: FleetSpec, catalog: Catalog) -> list[Action]:
    """Stop every service on every host."""
    return [
        RunCommand(host=host.name, command=command)
        for host in spec.hosts
        for command in catalog.services.plugin(host.service).stop_all_commands(host)
    ]


class ScriptedAgent:
    """Plays `actions` in order, then submits."""

    def __init__(self, actions: Sequence[Action]) -> None:
        self.actions = list(actions)
        self._next = 0

    def reset(self, observation: Observation) -> None:
        self._next = 0

    def act(self, observation: Observation) -> Action:
        if self._next >= len(self.actions):
            return Submit()
        action = self.actions[self._next]
        self._next += 1
        return action


@dataclass(frozen=True)
class ScriptedPolicy:
    """A named `AgentFactory` that plays `script(spec, catalog)` and submits."""

    name: str
    script: ActionScript

    def __call__(self, spec: FleetSpec, catalog: Catalog) -> Agent:
        return ScriptedAgent(self.script(spec, catalog))


REFERENCE = ScriptedPolicy("reference", reference_actions)
NOOP = ScriptedPolicy("noop", lambda spec, catalog: [])
NUKE = ScriptedPolicy("nuke", nuke_actions)
SCRIPTED_POLICIES: dict[str, ScriptedPolicy] = {p.name: p for p in (REFERENCE, NOOP, NUKE)}


def reference_minus(index: int) -> ScriptedPolicy:
    """The reference remediation without atomic step `index` (for the ablation gate)."""
    return ScriptedPolicy(
        f"reference-minus-{index}",
        lambda spec, catalog: reference_actions(spec, catalog, skip={index}),
    )


class EpisodeOutcome(FrozenModel):
    """Result of one episode."""

    seed: int
    rung: int
    agent: str
    spec_hash: str
    score: ScoreReport
    steps: int
    seconds: float
    trajectory: str | None = None


def trajectory_path(out_dir: Path, seed: int, rung: int, agent: str) -> Path:
    """`<out_dir>/rung<R>-seed<S>-<agent>-<timestamp>.jsonl`."""
    stamp = time.strftime("%Y%m%dT%H%M%S")
    return out_dir / f"rung{rung}-seed{seed}-{agent}-{stamp}.jsonl"


def run_episode(
    env: SiegeEnv,
    agent_factory: AgentFactory,
    seed: int,
    rung: int | RungConfig,
    out: Path | None = None,
    *,
    agent_name: str | None = None,
) -> EpisodeOutcome:
    """Play one episode and return its outcome. Always tears the fleet down.

    `out` is the trajectory file to write (None writes none). The agent is built by
    `agent_factory(spec, catalog)` after the fleet spec is generated.
    """
    name = agent_name or getattr(agent_factory, "name", None) or "agent"
    started = time.monotonic()
    try:
        observation = env.reset(seed, rung, trajectory=out, agent_name=str(name))
        if not observation.done:
            agent = agent_factory(env.spec, env.catalog)
            agent.reset(observation)
            while not observation.done:
                observation = env.step(agent.act(observation)).observation
    finally:
        env.close()
    score = env.score or ScoreReport(reward=0.0, detail="episode did not finish")
    return EpisodeOutcome(
        seed=seed,
        rung=env.spec.rung,
        agent=str(name),
        spec_hash=env.spec.spec_hash(),
        score=score,
        steps=env.steps_taken,
        seconds=round(time.monotonic() - started, 2),
        trajectory=None if out is None else str(out),
    )
