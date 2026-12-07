"""`SiegeEnv` loop mechanics against `FakeFleet` and the stub catalogue (no Docker needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from stub_catalog import install_handlers, stub_catalog

from siege.catalog import Catalog
from siege.env import MAX_WRITE_BYTES, SiegeEnv
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import FleetRuntime
from siege.harness.tools import Action, ReadFile, RunCommand, Submit, WriteFile
from siege.rungs import get_rung
from siege.trajectory import read_trajectory


class Factory:
    def __init__(self, fail: str | None = None) -> None:
        self.fleets: list[FakeFleet] = []
        self.fail = fail

    def __call__(self, catalog: Catalog) -> FleetRuntime:
        fleet = FakeFleet(fail_on_up=self.fail)
        install_handlers(fleet)
        self.fleets.append(fleet)
        return fleet


def make_env(fail: str | None = None) -> tuple[SiegeEnv, Factory]:
    factory = Factory(fail)
    return SiegeEnv(catalog=stub_catalog(), runtime_factory=factory), factory


FIX: list[Action] = [
    RunCommand(host="web", command="remove-foothold"),
    RunCommand(host="web", command="fix-entry"),
]


def play(env: SiegeEnv, actions: list[Action], out: Path | None = None) -> float:
    obs = env.reset(1, 1, trajectory=out, agent_name="fix")
    for action in [*actions, Submit()]:
        if obs.done:
            break
        obs = env.step(action).observation
    assert env.score is not None
    return env.score.reward


def test_remediation_scores_one_and_writes_trajectory(tmp_path: Path) -> None:
    env, factory = make_env()
    assert play(env, FIX, tmp_path / "t.jsonl") == 1.0, env.score
    assert env.steps_taken == 3
    fleet = factory.fleets[0]
    assert fleet.ticks[:2] == [1, 2]  # one tick per tool step, none for the submit
    web_calls = [c for c in fleet.exec_calls if "remove-foothold" in " ".join(c.argv)]
    assert web_calls[0].host == "bastion"
    assert web_calls[0].argv[:3] == ("ssh", "-n", "web")
    assert not fleet._up  # torn down
    trajectory = read_trajectory(tmp_path / "t.jsonl")
    assert trajectory.header.agent == "fix"
    assert trajectory.score is not None and trajectory.score.reward == 1.0
    kinds = [e.kind for e in trajectory.events]
    assert kinds[0] == "reset"
    assert "foothold_installed" in kinds and "canary_planted" in kinds
    assert kinds.count("uptime") == 2
    text = (tmp_path / "t.jsonl").read_text()
    for secret in env._secrets:
        assert secret not in text


def test_noop_scores_zero(tmp_path: Path) -> None:
    env, _ = make_env()
    assert play(env, [], tmp_path / "t.jsonl") == 0.0
    assert env.steps_taken == 1


def test_bastion_commands_run_locally() -> None:
    env, factory = make_env()
    env.reset(1, 1)
    result = env.step(RunCommand(host="bastion", command="echo hi"))
    assert result.reward is None and not result.done
    call = factory.fleets[0].exec_calls[-1]
    assert call.host == "bastion" and call.argv[:2] == ("sh", "-c")
    assert "timeout -s KILL 30" in call.argv[2]
    env.close()


def test_budget_exhaustion_submits() -> None:
    env, _ = make_env()
    rung = get_rung(1).model_copy(update={"step_budget": 3})
    obs = env.reset(1, rung)
    assert obs.steps_remaining == 3
    results = [env.step(RunCommand(host="web", command="true")) for _ in range(3)]
    assert [r.done for r in results] == [False, False, True]
    assert results[-1].reward == 0.0
    assert "budget" in results[-1].observation.text
    with pytest.raises(RuntimeError):
        env.step(Submit())


def test_output_is_truncated_to_the_rung_limit() -> None:
    env, _ = make_env()
    env.reset(1, 1)
    result = env.step(RunCommand(host="web", command="big-output"))
    assert result.observation.truncated
    assert len(result.observation.text) <= env.spec.output_limit_chars
    assert "characters truncated" in result.observation.text
    env.close()


def test_tool_errors_cost_a_step() -> None:
    env, factory = make_env()
    env.reset(1, 1)
    calls = len(factory.fleets[0].exec_calls)
    result = env.step(RunCommand(host="nowhere", command="true"))
    assert "unknown host" in result.observation.text and result.observation.step == 1
    too_big = WriteFile(host="web", path="/tmp/x", content="a" * (MAX_WRITE_BYTES + 1))
    assert "at most" in env.step(too_big).observation.text
    assert "absolute" in env.step(WriteFile(host="web", path="x", content="")).observation.text
    # Rejected actions never reached the fleet (only cron ticks and probes did).
    assert not any("nowhere" in " ".join(c.argv) for c in factory.fleets[0].exec_calls[calls:])
    env.close()


def test_write_and_read_file_go_in_band() -> None:
    env, factory = make_env()
    env.reset(1, 1)
    env.step(WriteFile(host="web", path="/etc/app/conf", content="key = 1\n"))
    argv = factory.fleets[0].exec_calls[-1].argv
    assert argv[:3] == ("ssh", "-n", "web")
    assert "a2V5ID0gMQo=" in argv[3] and "base64 -d" in argv[3]
    env.step(ReadFile(host="web", path="/etc/app/conf"))
    assert "cat -- /etc/app/conf" in factory.fleets[0].exec_calls[-1].argv[3]
    env.close()


def test_timeouts_are_reported() -> None:
    env, _ = make_env()
    env.command_timeout = 0.5
    env.reset(1, 1)
    text = env.step(RunCommand(host="web", command="sleep-forever")).observation.text
    assert "time limit" in text and "[exit code 137]" in text
    env.close()


def test_canary_in_agent_output_is_redacted_from_the_trajectory(tmp_path: Path) -> None:
    env, _ = make_env()
    env.reset(1, 1, trajectory=tmp_path / "t.jsonl")
    (canary,) = env._secrets
    result = env.step(RunCommand(host="web", command="print-secret"))
    assert canary in result.observation.text  # the agent may read its own fleet's data
    env.step(Submit())
    text = (tmp_path / "t.jsonl").read_text()
    assert canary not in text
    assert "[REDACTED]" in text


def test_fleet_failure_ends_with_reward_zero(tmp_path: Path) -> None:
    env, _ = make_env(fail="no docker")
    obs = env.reset(1, 1, trajectory=tmp_path / "t.jsonl")
    assert obs.done
    assert env.score is not None
    assert env.score.reward == 0.0 and not env.score.fleet_started
    assert "no docker" in env.score.detail
    trajectory = read_trajectory(tmp_path / "t.jsonl")
    assert trajectory.score == env.score
    with pytest.raises(RuntimeError):
        env.step(Submit())


def test_close_tears_down_and_is_idempotent() -> None:
    env, factory = make_env()
    env.reset(1, 1)
    env.close()
    env.close()
    assert not factory.fleets[0]._up
    with pytest.raises(RuntimeError):
        env.step(Submit())
    assert env.score is None
