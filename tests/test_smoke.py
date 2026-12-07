"""Smoke tests: the package imports and the CLI responds."""

from typer.testing import CliRunner

import siege
from siege.cli import app

runner = CliRunner()


def test_package_imports() -> None:
    assert siege.__version__ == "0.0.1"


def test_cli_help_exits_zero() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Siege" in result.output


def test_cli_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert siege.__version__ in result.output
