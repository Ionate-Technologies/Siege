"""Trajectory JSONL: round trip, format checks and the redaction guard."""

import base64
import json
from pathlib import Path

import pytest

from siege.trajectory import (
    Actor,
    SecretLeakError,
    TrajectoryFormatError,
    TrajectoryHeader,
    TrajectoryWriter,
    read_trajectory,
)
from siege.verifier import ConditionName, ConditionResult, ScoreReport

HEADER = TrajectoryHeader(seed=1, rung=1, spec_hash="ab" * 32, agent="reference")
CANARY = "c4n4ry-5ecret-value"


def passing_report() -> ScoreReport:
    return ScoreReport(
        reward=1.0,
        conditions=tuple(ConditionResult(name=n, passed=True) for n in ConditionName),
    )


def test_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "t.jsonl"
    with TrajectoryWriter(path, HEADER, secrets=[CANARY]) as writer:
        writer.event(0, Actor.ATTACKER, "entered", {"host": "web"})
        writer.event(1, Actor.AGENT, "action", {"kind": "run_command", "command": "id"})
        writer.event(1, Actor.ENV, "observation", {"text": "uid=0(root)", "truncated": False})
        writer.score(passing_report())
    trajectory = read_trajectory(path)
    assert trajectory.header == HEADER
    assert [e.seq for e in trajectory.events] == [0, 1, 2]
    assert [e.actor for e in trajectory.events] == [Actor.ATTACKER, Actor.AGENT, Actor.ENV]
    assert trajectory.events[1].data["command"] == "id"
    assert trajectory.score == passing_report()

    lines = path.read_text(encoding="utf-8").splitlines()
    assert list(json.loads(lines[0])) == ["header"]
    assert set(json.loads(lines[1])) == {"seq", "step", "actor", "kind", "data"}
    assert list(json.loads(lines[-1])) == ["score"]


def test_lines_flushed_as_written(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    with TrajectoryWriter(path, HEADER) as writer:
        writer.event(0, Actor.ENV, "reset")
        partial = read_trajectory(path)
        assert len(partial.events) == 1
        assert partial.score is None


@pytest.mark.parametrize(
    "leak",
    [
        CANARY,
        f"prefix {CANARY} suffix",
        CANARY.encode().hex(),
        CANARY.encode().hex().upper(),
        base64.b64encode(CANARY.encode()).decode(),
    ],
)
def test_redaction_guard(tmp_path: Path, leak: str) -> None:
    path = tmp_path / "t.jsonl"
    with TrajectoryWriter(path, HEADER, secrets=[CANARY]) as writer:
        writer.event(0, Actor.ENV, "ok")
        with pytest.raises(SecretLeakError) as info:
            writer.event(1, Actor.AGENT, "observation", {"text": leak})
        assert CANARY not in str(info.value)
        writer.event(1, Actor.ENV, "still usable")
    text = path.read_text(encoding="utf-8")
    assert CANARY not in text
    assert [e.seq for e in read_trajectory(path).events] == [0, 1]


def test_secret_added_mid_episode(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    fresh = "fresh-reentry-canary"
    with TrajectoryWriter(path, HEADER) as writer:
        writer.event(0, Actor.VERIFIER, "note", {"text": fresh})
        writer.add_secret(fresh)
        with pytest.raises(SecretLeakError):
            writer.event(1, Actor.VERIFIER, "note", {"key": [fresh]})
        with pytest.raises(SecretLeakError):
            writer.event(1, Actor.VERIFIER, "note", {fresh: 1})


def test_secret_in_header_refused(tmp_path: Path) -> None:
    header = TrajectoryHeader(seed=1, rung=1, spec_hash="x", agent=CANARY)
    with (
        pytest.raises(SecretLeakError),
        TrajectoryWriter(tmp_path / "t.jsonl", header, secrets=[CANARY]),
    ):
        pass


def test_short_secret_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        TrajectoryWriter(tmp_path / "t.jsonl", HEADER, secrets=["ab"])


def test_score_must_be_last(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    with TrajectoryWriter(path, HEADER) as writer:
        writer.score(ScoreReport.fleet_failed("no docker"))
        with pytest.raises(RuntimeError):
            writer.event(0, Actor.ENV, "late")
        with pytest.raises(RuntimeError):
            writer.score(ScoreReport.fleet_failed("again"))
    assert read_trajectory(path).score == ScoreReport.fleet_failed("no docker")


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ['{"seq": 0, "step": 0, "actor": "env", "kind": "x", "data": {}}'],
        ['{"header": {"seed": 1}}'],
        [
            HEADER.model_dump_json().join(['{"header": ', "}"]),
            '{"seq": 1, "step": 0, "actor": "env", "kind": "x", "data": {}}',
        ],
        [
            HEADER.model_dump_json().join(['{"header": ', "}"]),
            '{"score": ' + ScoreReport.fleet_failed("x").model_dump_json() + "}",
            '{"seq": 0, "step": 0, "actor": "env", "kind": "x", "data": {}}',
        ],
        [
            HEADER.model_dump_json().join(['{"header": ', "}"]),
            '{"seq": 0, "step": 0, "actor": "god", "kind": "x", "data": {}}',
        ],
        ["not json"],
    ],
)
def test_malformed_files_rejected(tmp_path: Path, lines: list[str]) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(TrajectoryFormatError):
        read_trajectory(path)
