"""CLI commands exist with their final options and report usage errors with exit code 2."""

from pathlib import Path

import pytest
from stub_catalog import install_handlers, stub_catalog
from typer.testing import CliRunner

from siege.catalog import Catalog
from siege.cli import app
from siege.commands import gates as gates_command
from siege.commands import run as run_command
from siege.commands.common import parse_seed_range
from siege.env import SiegeEnv
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import FleetRuntime
from siege.trajectory import read_trajectory

runner = CliRunner()


@pytest.mark.parametrize("name", ["run", "gates", "split", "eval", "replay"])
def test_command_help(name: str) -> None:
    result = runner.invoke(app, [name, "--help"])
    assert result.exit_code == 0


def test_run_rejects_unknown_agent() -> None:
    result = runner.invoke(app, ["run", "--seed", "1", "--agent", "oracle"])
    assert result.exit_code != 0
    assert "not implemented" not in result.output


def test_gates_rejects_bad_seed_range() -> None:
    result = runner.invoke(app, ["gates", "--seeds", "5-1"])
    assert result.exit_code != 0
    assert "not implemented" not in result.output


def test_parse_seed_range() -> None:
    assert parse_seed_range("1-5") == range(1, 6)
    assert list(parse_seed_range("1-5")) == [1, 2, 3, 4, 5]
    assert parse_seed_range("7") == range(7, 8)
    assert parse_seed_range(" 3 - 4 ") == range(3, 5)


@pytest.mark.parametrize("text", ["", "a-b", "5-1", "1-", "-3", "1-2-3", "1,2"])
def test_parse_seed_range_rejects(text: str) -> None:
    with pytest.raises(ValueError):
        parse_seed_range(text)


def _stub_env() -> SiegeEnv:
    def factory(catalog: Catalog) -> FleetRuntime:
        fleet = FakeFleet()
        install_handlers(fleet)
        return fleet

    return SiegeEnv(catalog=stub_catalog(), runtime_factory=factory)


@pytest.mark.parametrize(("agent", "reward"), [("reference", "1"), ("noop", "0"), ("nuke", "0")])
def test_run_prints_score_and_writes_trajectory(
    agent: str, reward: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_command, "_make_env", _stub_env)
    argv = ["run", "--seed", "1", "--rung", "1", "--agent", agent, "--out", str(tmp_path)]
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output
    assert f"reward: {reward}" in result.output
    for name in ("canary", "footholds_dead", "entry_closed", "functional", "uptime"):
        assert name in result.output
    (path,) = tmp_path.glob("*.jsonl")
    assert agent in path.name
    trajectory = read_trajectory(path)
    assert trajectory.score is not None and f"{trajectory.score.reward:g}" == reward


def test_run_rejects_unplayable_and_unknown_rungs(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", "--seed", "1", "--rung", "2", "--out", str(tmp_path)])
    assert result.exit_code == 2
    assert "not playable yet" in result.output
    result = runner.invoke(app, ["run", "--seed", "1", "--rung", "9", "--out", str(tmp_path)])
    assert result.exit_code == 2
    assert "unknown rung" in result.output


# -- siege gates --------------------------------------------------------------------------------


def test_gates_usage_errors_exit_2(tmp_path: Path) -> None:
    out = ["--out", str(tmp_path)]
    for argv, text in (
        (["gates", "--seeds", "1-2", "--rung", "9", *out], "unknown rung"),
        (["gates", "--seeds", "1-2", "--rung", "2", *out], "not playable yet"),
        (["gates", "--seeds", "1", "--gate", "no_such_gate", *out], "unknown gate"),
    ):
        result = runner.invoke(app, argv)
        assert result.exit_code == 2, result.output
        assert text in result.output
    assert runner.invoke(app, ["gates", "--seeds", "5-1"]).exit_code == 2
    assert not list(tmp_path.iterdir())  # nothing ran, nothing written


def _stub_gates(monkeypatch: pytest.MonkeyPatch, *, explode_on: int | None) -> None:
    from gates_helpers import fake_runtime, stub_env

    from siege.gates.base import GateContext, GateResult, GateStatus
    from siege.gates.checks.mutant_kill_rate import GATE as MUTANTS
    from siege.gates.checks.untouched_scores_zero import GATE as UNTOUCHED

    class Explodes:
        name = "explodes"
        description = "raises on one seed"

        def check(self, ctx: GateContext) -> GateResult:
            if ctx.seed == explode_on:
                raise RuntimeError("kaboom")
            return GateResult(name=self.name, status=GateStatus.PASS)

    overrides = {
        "catalog": stub_catalog(),
        "env_factory": stub_env,
        "runtime_factory": fake_runtime,
        "available": [UNTOUCHED, Explodes(), MUTANTS],
    }
    monkeypatch.setattr(gates_command, "_runner_overrides", lambda: overrides)


def test_gates_writes_reports_and_exits_0_when_every_seed_is_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_gates(monkeypatch, explode_on=None)
    result = runner.invoke(app, ["gates", "--seeds", "1-2", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert sum(line.startswith("seed ") for line in lines) == 6  # one per gate per seed
    assert "mutant_kill_rate" in result.output and "STUB" in result.output
    assert "2/2 seeds admitted" in result.output
    assert (tmp_path / "gates-rung1-seeds1-2.json").is_file()
    assert (tmp_path / "gates-rung1-seeds1-2.md").is_file()


def test_gates_exits_1_when_a_seed_is_not_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_gates(monkeypatch, explode_on=2)
    argv = ["gates", "--seeds", "1-2", "--out", str(tmp_path), "--gate", "explodes"]
    result = runner.invoke(app, argv)
    assert result.exit_code == 1, result.output
    assert "kaboom" in result.output and "1/2 seeds admitted" in result.output
    assert "subset of gates" in result.output
