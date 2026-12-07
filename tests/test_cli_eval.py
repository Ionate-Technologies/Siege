"""`siege eval` on small synthetic results files."""

import json
from pathlib import Path

from typer.testing import CliRunner

from siege.cli import app
from siege.evals import EpisodeResult, write_results

runner = CliRunner()
ALL = {
    "canary": True,
    "footholds_dead": True,
    "entry_closed": True,
    "functional": True,
    "uptime": True,
}


def episode(seed: int, passed: bool, model: str) -> EpisodeResult:
    conditions = dict(ALL) if passed else {**ALL, "canary": False}
    return EpisodeResult(
        task_id=f"r1-s{seed}",
        seed=seed,
        rung=1,
        split="val",
        model=model,
        reward=1.0 if passed else 0.0,
        conditions=conditions,
    )


def make(path: Path, model: str, outcomes: list[bool]) -> Path:
    write_results(path, [episode(i, ok, model) for i, ok in enumerate(outcomes)])
    return path


def test_eval_prints_markdown(tmp_path: Path) -> None:
    a = make(tmp_path / "a.jsonl", "m", [True, True, False, True])
    result = runner.invoke(app, ["eval", "--results", str(a)])
    assert result.exit_code == 0, result.output
    assert "Overall pass@1: 75.0%" in result.output
    assert "McNemar" not in result.output


def test_eval_multiple_results_files(tmp_path: Path) -> None:
    a = make(tmp_path / "a.jsonl", "m", [True, False])
    b = tmp_path / "b.jsonl"
    write_results(b, [episode(5, True, "m"), episode(6, True, "m")])
    result = runner.invoke(app, ["eval", "--results", str(a), "--results", str(b)])
    assert result.exit_code == 0, result.output
    assert "Episodes: 4" in result.output


def test_eval_compare_and_out(tmp_path: Path) -> None:
    a = make(tmp_path / "a.jsonl", "a", [True, True, True, True, False, False])
    b = make(tmp_path / "b.jsonl", "b", [False, False, True, False, False, True])
    out = tmp_path / "rep"
    result = runner.invoke(
        app, ["eval", "--results", str(a), "--compare", str(b), "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "Paired comparison (exact McNemar)" in (out / "report.md").read_text(encoding="utf-8")
    data = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert data["comparison"]["mcnemar"]["n_pairs"] == 6


def test_eval_compare_task_mismatch_fails(tmp_path: Path) -> None:
    a = make(tmp_path / "a.jsonl", "a", [True, False])
    b = make(tmp_path / "b.jsonl", "b", [True, False, True])
    result = runner.invoke(app, ["eval", "--results", str(a), "--compare", str(b)])
    assert result.exit_code == 1


def test_eval_missing_file_fails(tmp_path: Path) -> None:
    result = runner.invoke(app, ["eval", "--results", str(tmp_path / "nope.jsonl")])
    assert result.exit_code == 1
    assert "siege eval" in result.output
