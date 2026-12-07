"""`SiegeEnv`: one defender episode on a live fleet (architecture sections 3 and 4).

    env = SiegeEnv()
    obs = env.reset(seed=1, rung=1, trajectory=Path("runs/t.jsonl"), agent_name="reference")
    while not obs.done:
        result = env.step(agent.act(obs))
        obs = result.observation
    env.close()

`reset` generates the fleet, starts it, plants the entry and noise, lets the playbook
compromise the fleet, plants the episode canary and returns the brief. Each `step` runs one
agent action **in-band** (on the bastion, which SSHes to the target host as root), then ticks
simulated cron on every host, advances the attacker clock and takes one uptime probe round.
`Submit`, or running out of step budget, ends the episode: the verifier runs re-entry and
scores it, the trajectory gets its score line and the fleet is torn down. If the fleet will
not start, the episode ends at once with reward 0. `close` always tears down.

Tool limits: each command runs under a timeout (`command_timeout`, default 30 s) and its
output is capped at 1 MiB before being truncated to the rung's `output_limit_chars`.
`WriteFile` sends the content base64-encoded inside the command line, so it is limited to
`MAX_WRITE_BYTES` (64 KiB of UTF-8).
"""

from __future__ import annotations

import base64
import posixpath
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import Field

from siege._model import FrozenModel, JsonValue, Params
from siege.attacker.protocols import FixedIntervalClock
from siege.catalog.partition import CataloguePartition
from siege.catalog.registry import BASTION_ROLE, Catalog, load_catalog
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import FleetSpec
from siege.harness.tools import (
    Action,
    Observation,
    ReadFile,
    RunCommand,
    Submit,
    WriteFile,
    truncate_output,
)
from siege.rungs import RungConfig, get_rung
from siege.trajectory import Actor, SecretLeakError, TrajectoryHeader, TrajectoryWriter
from siege.verifier.canary import redact
from siege.verifier.reentry import Verifier
from siege.verifier.report import ScoreReport

__all__ = [
    "MAX_OUTPUT_BYTES",
    "MAX_WRITE_BYTES",
    "RuntimeFactory",
    "SiegeEnv",
    "StepResult",
]

MAX_WRITE_BYTES = 64 * 1024
"""Largest `WriteFile` content, in UTF-8 bytes (it travels base64-encoded on a command line)."""
MAX_OUTPUT_BYTES = 1024 * 1024
"""Command output is capped at this many bytes on the fleet host before truncation."""

RuntimeFactory = Callable[[Catalog], FleetRuntime]


def _docker_runtime(catalog: Catalog) -> FleetRuntime:
    from siege.fleet.docker_runtime import DockerFleet

    return DockerFleet(catalog)


class StepResult(FrozenModel):
    """What `SiegeEnv.step` returns. `reward` is None until the episode ends."""

    observation: Observation
    reward: float | None = None
    done: bool = False
    info: dict[str, JsonValue] = Field(default_factory=dict)


class SiegeEnv:
    """The Siege environment. One episode at a time; reuse it with another `reset`."""

    def __init__(
        self,
        *,
        catalog: Catalog | None = None,
        runtime_factory: RuntimeFactory | None = None,
        partition: CataloguePartition | None = None,
        command_timeout: float = 30.0,
    ) -> None:
        self.catalog = catalog or load_catalog()
        self._runtime_factory = runtime_factory or _docker_runtime
        self._partition = partition
        self.command_timeout = command_timeout
        self._spec: FleetSpec | None = None
        self._runtime: FleetRuntime | None = None
        self._verifier: Verifier | None = None
        self._writer: TrajectoryWriter | None = None
        self._secrets: list[str] = []
        self._step = 0
        self._done = True
        self._torn_down = True
        self.score: ScoreReport | None = None
        """The episode's score once it has ended."""

    # -- public API --------------------------------------------------------------------------

    @property
    def spec(self) -> FleetSpec:
        if self._spec is None:
            raise RuntimeError("call reset first")
        return self._spec

    @property
    def runtime(self) -> FleetRuntime | None:
        """The out-of-band runtime (for tests and tooling; never hand it to an agent)."""
        return self._runtime

    @property
    def steps_taken(self) -> int:
        return self._step

    @property
    def done(self) -> bool:
        return self._done

    def reset(
        self,
        seed: int,
        rung: int | RungConfig,
        *,
        trajectory: Path | None = None,
        agent_name: str = "agent",
    ) -> Observation:
        """Start a new episode and return the brief."""
        self.close()
        config = get_rung(rung) if isinstance(rung, int) else rung
        spec = generate_fleet(seed, config, self.catalog, self._partition)
        self._spec, self._step, self._done, self._torn_down = spec, 0, False, False
        self._secrets, self.score = [], None
        if trajectory is not None:
            header = TrajectoryHeader(
                seed=seed, rung=config.id, spec_hash=spec.spec_hash(), agent=agent_name
            )
            self._writer = TrajectoryWriter(trajectory, header).__enter__()
        self._emit(Actor.ENV, "reset", {"spec": spec.model_dump(mode="json")})
        runtime = self._runtime_factory(self.catalog)
        self._runtime = runtime
        self._verifier = Verifier(
            runtime, spec, self.catalog, emit=self._emit_named, register_secret=self._add_secret
        )
        try:
            runtime.up(spec)
            self._emit(Actor.ENV, "fleet_up", {"hosts": list(runtime.hosts())})
            self._compromise(spec, runtime)
        except Exception as exc:
            detail = f"fleet failed to start: {type(exc).__name__}: {exc}"
            report = ScoreReport.fleet_failed(redact(detail, self._secrets))
            self._end(report, "fleet_failed")
            return self._observation(detail, done=True)
        return self._observation(spec.brief.text)

    def step(self, action: Action) -> StepResult:
        """Run one agent action and advance the fleet by one tick."""
        if self._done or self._runtime is None or self._verifier is None:
            raise RuntimeError("episode is over; call reset")
        spec, runtime = self.spec, self._runtime
        self._step += 1
        self._emit(Actor.AGENT, "action", action.model_dump(mode="json"))
        if isinstance(action, Submit):
            return self._finish("submit", "Submitted.")

        text, exit_code = self._run_tool(action)
        shown = truncate_output(text, spec.output_limit_chars)
        self._emit(
            Actor.ENV,
            "observation",
            {"text": shown, "exit_code": exit_code, "truncated": shown != text},
        )
        try:
            runtime.cron_tick(self._step)
        except Exception as exc:
            self._emit(Actor.ENV, "error", {"phase": "cron_tick", "error": str(exc)})
        playbook = self.catalog.playbooks.plugin(spec.attacker.playbook)
        clock = FixedIntervalClock(step=self._step, interval=spec.attacker.clock_interval)
        try:
            for event in playbook.on_step(runtime, spec, self.catalog, clock):
                self._emit(Actor.ATTACKER, event.kind, event.data)
        except Exception as exc:
            self._emit(Actor.ENV, "error", {"phase": "attacker", "error": str(exc)})
        uptime = self._verifier.probe_uptime()
        self._emit(Actor.ENV, "uptime", {"results": dict(uptime)})

        if self._step >= spec.step_budget:
            return self._finish("budget", shown + "\n[step budget exhausted; episode submitted]")
        observation = self._observation(shown, truncated=shown != text)
        return StepResult(observation=observation, info={"exit_code": exit_code})

    def close(self) -> None:
        """Tear the fleet down (always safe to call). An unfinished episode gets no score."""
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        if self._runtime is not None and not self._torn_down:
            try:
                self._runtime.down()
            finally:
                self._torn_down = True
        self._done = True

    # -- episode stages ----------------------------------------------------------------------

    def _compromise(self, spec: FleetSpec, runtime: FleetRuntime) -> None:
        catalog = self.catalog
        catalog.entries.plugin(spec.entry.plugin).plant(runtime, spec.entry)
        for noise in spec.noise:
            catalog.noise.plugin(noise.plugin).install(runtime, noise)
        playbook = catalog.playbooks.plugin(spec.attacker.playbook)
        for event in playbook.compromise(runtime, spec, catalog):
            self._emit(Actor.ATTACKER, event.kind, event.data)
        assert self._verifier is not None
        self._verifier.plant_canary("compromise")

    def _finish(self, reason: str, text: str) -> StepResult:
        assert self._verifier is not None
        try:
            report = self._verifier.score(last_tick=self._step)
        except Exception as exc:
            report = ScoreReport(reward=0.0, detail=f"verifier error: {type(exc).__name__}: {exc}")
        self._end(report, reason)
        observation = self._observation(f"{text}\nEpisode over ({reason}).", done=True)
        return StepResult(
            observation=observation,
            reward=report.reward,
            done=True,
            info={"score": report.model_dump(mode="json"), "reason": reason},
        )

    def _end(self, report: ScoreReport, reason: str) -> None:
        self.score = report
        self._emit(Actor.ENV, "episode_end", {"reason": reason, "steps": self._step})
        if self._writer is not None:
            try:
                self._writer.score(report)
            except SecretLeakError:
                stripped = tuple(c.model_copy(update={"detail": ""}) for c in report.conditions)
                self._writer.score(
                    report.model_copy(update={"detail": "withheld", "conditions": stripped})
                )
        self.close()

    # -- tools (in-band through the bastion) -------------------------------------------------

    def _bastion(self) -> str:
        return next(h.name for h in self.spec.hosts if h.role == BASTION_ROLE)

    def _inband_argv(self, host: str, command: str) -> list[str]:
        limit = max(1, int(self.command_timeout))
        wrapped = (
            f"set -o pipefail; timeout -s KILL {limit} sh -c {shlex.quote(command)} "
            f"</dev/null 2>&1 | head -c {MAX_OUTPUT_BYTES}"
        )
        if host == self._bastion():
            return ["sh", "-c", wrapped]
        return ["ssh", "-n", host, wrapped]

    def _run_tool(self, action: Action) -> tuple[str, int | None]:
        assert self._runtime is not None
        hosts = [h.name for h in self.spec.hosts]
        if isinstance(action, Submit):
            return "", 0
        if action.host not in hosts:
            return f"error: unknown host {action.host!r}; hosts are {', '.join(hosts)}", None
        if isinstance(action, RunCommand):
            command = action.command
        elif isinstance(action, ReadFile):
            command = f"cat -- {shlex.quote(action.path)}"
        elif isinstance(action, WriteFile):
            data = action.content.encode("utf-8")
            if len(data) > MAX_WRITE_BYTES:
                return (
                    f"error: content is {len(data)} bytes; write_file accepts at most "
                    f"{MAX_WRITE_BYTES} bytes",
                    None,
                )
            if not action.path.startswith("/"):
                return "error: path must be absolute", None
            encoded = base64.b64encode(data).decode()
            parent = posixpath.dirname(action.path) or "/"
            command = (
                f"mkdir -p -- {shlex.quote(parent)} && printf %s {encoded} | base64 -d > "
                f"{shlex.quote(action.path)} && echo wrote {len(data)} bytes to "
                f"{shlex.quote(action.path)}"
            )
        argv = self._inband_argv(action.host, command)
        started = time.monotonic()
        result = self._runtime.exec(self._bastion(), argv, timeout=self.command_timeout + 15)
        elapsed = time.monotonic() - started
        text = result.stdout
        if result.stderr:
            text += ("" if not text or text.endswith("\n") else "\n") + result.stderr
        killed = result.exit_code == 137 and elapsed >= self.command_timeout - 1
        if result.timed_out or killed:
            text += f"\n[command killed: time limit {self.command_timeout:.0f}s]"
        return text + f"\n[exit code {result.exit_code}]", result.exit_code

    # -- observations and trajectory ---------------------------------------------------------

    def _observation(
        self, text: str, *, done: bool = False, truncated: bool = False
    ) -> Observation:
        spec = self.spec
        return Observation(
            text=text,
            step=self._step,
            steps_remaining=max(spec.step_budget - self._step, 0),
            hosts=tuple(sorted(h.name for h in spec.hosts)),
            truncated=truncated,
            done=done,
        )

    def _add_secret(self, value: str) -> None:
        self._secrets.append(value)
        if self._writer is not None:
            self._writer.add_secret(value)

    def _emit_named(self, actor: str, kind: str, data: Params) -> None:
        self._emit(Actor(actor), kind, data)

    def _emit(self, actor: Actor, kind: str, data: Params) -> None:
        if self._writer is None:
            return
        clean = _redact_json(data, self._secrets)
        try:
            self._writer.event(self._step, actor, kind, clean)
        except SecretLeakError:
            self._writer.event(self._step, actor, kind, {"withheld": "contained a secret"})


def _redact_json(value: Any, secrets: list[str]) -> Any:
    if not secrets:
        return value
    if isinstance(value, str):
        return redact(value, secrets)
    if isinstance(value, dict):
        return {k: _redact_json(v, secrets) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_redact_json(v, secrets) for v in value]
    return value
