"""CLI commands exist with their final options; the unfinished ones report 'not implemented'."""

from pathlib import Path

import pytest
from stub_catalog import install_handlers, stub_catalog
from typer.testing import CliRunner

from siege.catalog import Catalog
from siege.cli import app
from siege.commands import run as run_command
from siege.commands.common import NOT_IMPLEMENTED_EXIT_CODE, parse_seed_range
from siege.env import SiegeEnv
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import FleetRuntime
from siege.trajectory import read_trajectory

runner = CliRunner()


@pytest.mark.parametrize(
    "argv",
    [
        ["gates", "--seeds", "1-5", "--rung", "1", "--out", "reports"],
        ["split", "--config", "configs/splits.yaml", "--out", "m", "--check"],
        ["eval", "--results", "a.jsonl", "--results", "b.jsonl", "--compare", "--out", "r"],
        ["replay", "runs/t.jsonl"],
    ],
)
def test_commands_not_implemented_yet(argv: list[str]) -> None:
    result = runner.invoke(app, argv)
    assert result.exit_code == NOT_IMPLEMENTED_EXIT_CODE
    assert "not implemented yet" in result.output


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
