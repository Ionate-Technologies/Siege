"""`siege replay` on a trajectory written with `TrajectoryWriter`."""

from pathlib import Path

from typer.testing import CliRunner

from siege.cli import app
from siege.trajectory import Actor, TrajectoryHeader, TrajectoryWriter
from siege.verifier import ConditionName, ConditionResult, ScoreReport

runner = CliRunner()


def write(path: Path, *, score: bool = True) -> None:
    header = TrajectoryHeader(seed=7, rung=1, spec_hash="ab" * 32, agent="scripted")
    with TrajectoryWriter(path, header) as w:
        w.event(0, Actor.ENV, "brief", {"text": "alert on web"})
        w.event(1, Actor.AGENT, "tool_call", {"tool": "run", "cmd": "x" * 300})
        w.event(1, Actor.ATTACKER, "action", {})
        if score:
            conditions = tuple(
                ConditionResult(name=n, passed=n is not ConditionName.UPTIME, detail="d")
                for n in ConditionName
            )
            w.score(ScoreReport(reward=0.0, conditions=conditions))


def test_replay_shows_header_timeline_and_score(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    write(path)
    result = runner.invoke(app, ["replay", str(path)])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "seed=7" in out and "agent=scripted" in out
    assert "tool_call" in out and "attacker" in out
    assert '{"text":"alert on web"}' in out
    assert "x" * 300 not in out and "..." in out
    assert "score: reward=0" in out
    assert "uptime" in out and "FAIL" in out and "pass" in out


def test_replay_without_score(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    write(path, score=False)
    result = runner.invoke(app, ["replay", str(path)])
    assert result.exit_code == 0
    assert "did not finish" in result.output


def test_replay_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["replay", str(tmp_path / "nope.jsonl")])
    assert result.exit_code == 1
    assert "siege replay" in result.output


def test_replay_invalid_file(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text("not json\n", encoding="utf-8")
    result = runner.invoke(app, ["replay", str(path)])
    assert result.exit_code == 1
