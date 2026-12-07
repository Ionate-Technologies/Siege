"""CLI commands exist with their final options and report 'not implemented' for now."""

import pytest
from typer.testing import CliRunner

from siege.cli import app
from siege.commands.common import NOT_IMPLEMENTED_EXIT_CODE, parse_seed_range

runner = CliRunner()


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--seed", "1", "--rung", "1", "--agent", "noop", "--out", "runs"],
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
