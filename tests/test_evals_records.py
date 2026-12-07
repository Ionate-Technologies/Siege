"""Tests for episode result records and JSONL storage."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from siege.evals.records import EpisodeResult, load_results, write_results


def make(task_id: str = "t1", reward: float = 1.0, **overrides: object) -> EpisodeResult:
    fields: dict[str, object] = {
        "task_id": task_id,
        "seed": 1,
        "rung": 1,
        "split": "val",
        "tier": None,
        "model": "m",
        "reward": reward,
        "conditions": {"canary": True, "uptime": reward == 1.0},
    }
    fields.update(overrides)
    return EpisodeResult.model_validate(fields)


def test_roundtrip(tmp_path: Path) -> None:
    results = [make("a"), make("b", 0.0, tier="T2", fleet_started=False)]
    path = tmp_path / "nested" / "out.jsonl"
    write_results(path, results)
    assert load_results([path]) == results


def test_load_multiple_files_and_blank_lines(tmp_path: Path) -> None:
    one, two = tmp_path / "1.jsonl", tmp_path / "2.jsonl"
    write_results(one, [make("a")])
    write_results(two, [make("b")])
    one.write_text(one.read_text() + "\n\n")
    assert [r.task_id for r in load_results([one, two])] == ["a", "b"]


def test_load_error_names_file_and_line(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text("{not json}\n")
    with pytest.raises(ValueError, match=r"bad\.jsonl:1"):
        load_results([path])


def test_reward_validation_rejects_half() -> None:
    with pytest.raises(ValidationError):
        make(reward=0.5)


def test_unknown_condition_rejected() -> None:
    with pytest.raises(ValidationError):
        make(conditions={"bogus": True})


def test_invalid_split_rejected() -> None:
    with pytest.raises(ValidationError):
        make(split="test")


def test_frozen_and_passed() -> None:
    result = make()
    assert result.passed
    with pytest.raises(ValidationError):
        result.reward = 0.0
