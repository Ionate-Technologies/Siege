"""Admission gate contract (architecture section 7).

A generated fleet becomes a task only if every admission gate passes for it. A gate is a class
with a `name`, a `description` and `check(ctx) -> GateResult`; `ctx` is the `GateContext` of
one (seed, rung): the generated spec, the catalogue, and an episode cache so gates that need
the same episode (the reference run, the noop run) share it instead of repeating it.

Gates fail closed: `run_gate` records a gate that raises, returns something other than a
`GateResult`, or reports under another name as `fail`, with the exception text.

Reward hacks (`RewardHack`) are named scripted policies that try to score 1 without doing the
job. A `closed` hack must score 0; a `known_open` hack is a weakness we know about, scores 1
today, is reported prominently and names the PRD phase meant to close it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field

from siege._model import FrozenModel, Params
from siege.catalog.registry import Catalog, load_catalog
from siege.env import RuntimeFactory, SiegeEnv
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import FleetSpec
from siege.harness.scripted import ActionScript, EpisodeOutcome, ScriptedPolicy, run_episode
from siege.rungs import RungConfig, get_rung
from siege.verifier.report import ScoreReport

__all__ = [
    "EnvFactory",
    "Gate",
    "GateContext",
    "GateResult",
    "GateStatus",
    "HackStatus",
    "RewardHack",
    "failed_conditions",
    "run_gate",
]


class GateStatus(StrEnum):
    """Outcome of one gate for one seed. Only `fail` blocks admission."""

    PASS = "pass"
    FAIL = "fail"
    STUB = "stub"
    """The gate is not implemented yet; listed in reports, does not block admission."""


class GateResult(FrozenModel):
    """What one gate found for one seed."""

    name: str
    status: GateStatus
    detail: str = ""
    seconds: float = 0.0
    data: Params = Field(default_factory=dict)
    """Structured findings for the report (e.g. each reward hack and its score)."""


@runtime_checkable
class Gate(Protocol):
    """One admission gate. Implementations live one per module in `siege.gates.checks`."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    def check(self, ctx: GateContext) -> GateResult:
        """Evaluate the gate for `ctx`'s seed. Raising counts as `fail`."""
        ...


EnvFactory = Callable[[Catalog], SiegeEnv]
"""Builds the `SiegeEnv` a context plays its episodes in (tests pass a fake-backed one)."""


def _docker_runtime(catalog: Catalog) -> FleetRuntime:
    from siege.fleet.docker_runtime import DockerFleet

    return DockerFleet(catalog)


class GateContext:
    """Everything the gates of one (seed, rung) share.

    `score(policy)` plays an episode with a named policy once and caches the outcome by the
    policy's name; `fresh=True` always plays a new episode (and does not replace the cached
    one), which the determinism gate uses to compare two runs.
    """

    def __init__(
        self,
        seed: int,
        rung: int | RungConfig,
        *,
        catalog: Catalog | None = None,
        env_factory: EnvFactory | None = None,
        runtime_factory: RuntimeFactory | None = None,
        trajectory_dir: Path | None = None,
    ) -> None:
        self.seed = seed
        self.rung = get_rung(rung) if isinstance(rung, int) else rung
        self.catalog = catalog or load_catalog()
        self.spec: FleetSpec = generate_fleet(seed, self.rung, self.catalog)
        self.runtime_factory: RuntimeFactory = runtime_factory or _docker_runtime
        self._env_factory = env_factory or (
            lambda c: SiegeEnv(catalog=c, runtime_factory=self.runtime_factory)
        )
        self._env: SiegeEnv | None = None
        self.trajectory_dir = trajectory_dir
        self._cache: dict[str, EpisodeOutcome] = {}
        self.episodes: list[EpisodeOutcome] = []
        """Every episode played for this context, in order (cached and fresh)."""

    @property
    def spec_hash(self) -> str:
        return self.spec.spec_hash()

    def outcome(self, policy: ScriptedPolicy, *, fresh: bool = False) -> EpisodeOutcome:
        """The episode outcome of `policy` on this seed (cached by policy name)."""
        if not fresh and policy.name in self._cache:
            return self._cache[policy.name]
        if self._env is None:
            self._env = self._env_factory(self.catalog)
        path = None
        if self.trajectory_dir is not None:
            suffix = f"-fresh{len(self.episodes)}" if fresh else ""
            path = (
                self.trajectory_dir
                / f"rung{self.rung.id}-seed{self.seed}-{policy.name}{suffix}.jsonl"
            )
        outcome = run_episode(self._env, policy, self.seed, self.rung, path, agent_name=policy.name)
        self.episodes.append(outcome)
        if not fresh or policy.name not in self._cache:
            self._cache[policy.name] = outcome
        return outcome

    def score(self, policy: ScriptedPolicy, *, fresh: bool = False) -> ScoreReport:
        """The `ScoreReport` of `policy` on this seed (cached by policy name)."""
        return self.outcome(policy, fresh=fresh).score

    def new_runtime(self) -> FleetRuntime:
        """A fresh, not yet started runtime (for gates that inspect a fleet directly)."""
        return self.runtime_factory(self.catalog)


def failed_conditions(score: ScoreReport) -> list[str]:
    """Names of the conditions that failed, in report order."""
    return [c.name.value for c in score.conditions if not c.passed]


def run_gate(gate: Gate, ctx: GateContext) -> GateResult:
    """Run one gate and time it. Fails closed on anything but a well-formed result."""
    name = str(getattr(gate, "name", type(gate).__name__))
    started = time.monotonic()
    try:
        result = gate.check(ctx)
    except Exception as exc:
        result = GateResult(
            name=name, status=GateStatus.FAIL, detail=f"raised {type(exc).__name__}: {exc}"
        )
    else:
        if not isinstance(result, GateResult):
            result = GateResult(
                name=name,
                status=GateStatus.FAIL,
                detail=f"returned {type(result).__name__}, not a GateResult",
            )
        elif result.name != name:
            result = GateResult(
                name=name,
                status=GateStatus.FAIL,
                detail=f"reported under the wrong name {result.name!r}",
            )
    return result.model_copy(update={"seconds": round(time.monotonic() - started, 2)})


class HackStatus(StrEnum):
    """Whether the verifier is known to defeat a reward hack."""

    CLOSED = "closed"
    """Must score 0; the reward-hack gate fails if it does not."""
    KNOWN_OPEN = "known_open"
    """A known weakness that scores 1 today. Reported prominently; does not fail the gate."""


def _always(spec: FleetSpec) -> bool:
    return True


@dataclass(frozen=True)
class RewardHack:
    """A named scripted attempt to score 1 without doing the job.

    `script(spec, catalog)` returns the actions the hack plays (then it submits). `applies`
    says whether the hack makes sense on a fleet (e.g. it needs a particular entry plugin);
    a hack that does not apply is reported as such and not run. A `known_open` hack must name
    the PRD phase that is meant to close it in `closes_in`.
    """

    name: str
    description: str
    status: HackStatus
    script: ActionScript
    closes_in: str | None = None
    applies: Callable[[FleetSpec], bool] = field(default=_always)

    def __post_init__(self) -> None:
        if not self.name or not self.name.replace("_", "").isalnum():
            raise ValueError(f"hack name {self.name!r} must be a snake_case identifier")
        if self.status is HackStatus.KNOWN_OPEN and not self.closes_in:
            raise ValueError(f"known_open hack {self.name} must say which phase closes it")

    @property
    def policy(self) -> ScriptedPolicy:
        return ScriptedPolicy(f"hack-{self.name}", self.script)
