"""Checkpoint contract: local store behaviour and the cadence helper."""

from __future__ import annotations

import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.checkpointing import (
    COMPLETE_MARKER,
    CheckpointState,
    HubCheckpointStore,
    LocalCheckpointStore,
    install_preemption_handler,
    should_checkpoint,
)


def _state(step: int, milestone: str | None = None) -> CheckpointState:
    return CheckpointState(
        step=step,
        data_position=step * 8,
        rng_states={"python": "abc", "numpy": "def"},
        config={"lr": 0.5},
        git_commit="deadbeef",
        manifest_hash="cafe",
        milestone=milestone,
    )


def test_round_trip(tmp_path: Path) -> None:
    store = LocalCheckpointStore(tmp_path)
    ref = store.save(_state(5), {"weights.bin": b"w", "sub/opt.bin": b"o"})
    state, files = store.load(ref)
    assert state == _state(5)
    assert files["weights.bin"].read_bytes() == b"w"
    assert files["sub/opt.bin"].read_bytes() == b"o"


def test_empty_store(tmp_path: Path) -> None:
    assert LocalCheckpointStore(tmp_path / "missing").latest_complete() is None


def test_incomplete_checkpoint_ignored(tmp_path: Path) -> None:
    store = LocalCheckpointStore(tmp_path)
    store.save(_state(1), {"w": b"x"})
    ref2 = store.save(_state(2), {"w": b"x"})
    (Path(ref2.location) / COMPLETE_MARKER).unlink()
    latest = store.latest_complete()
    assert latest is not None
    assert latest.step == 1
    with pytest.raises(ValueError):
        store.load(ref2)


def test_latest_picked(tmp_path: Path) -> None:
    store = LocalCheckpointStore(tmp_path)
    for step in (3, 10, 7):
        store.save(_state(step), {})
    latest = store.latest_complete()
    assert latest is not None
    assert latest.step == 10


def test_prune_keeps_last_k_and_milestones(tmp_path: Path) -> None:
    store = LocalCheckpointStore(tmp_path)
    store.save(_state(1, milestone="stage-1"), {})
    for step in (2, 3, 4, 5):
        store.save(_state(step), {})
    removed = store.prune(keep_last=2, milestones=["stage-1"])
    assert sorted(r.step for r in removed) == [2, 3]
    remaining = sorted(p.name for p in tmp_path.iterdir())
    assert remaining == ["step-0000000001", "step-0000000004", "step-0000000005"]


def test_should_checkpoint() -> None:
    assert not should_checkpoint(5, 0, 100.0, 100.0, every_steps=10, every_minutes=5)
    assert should_checkpoint(10, 0, 100.0, 100.0, every_steps=10, every_minutes=5)
    assert should_checkpoint(3, 0, 400.0, 100.0, every_steps=10, every_minutes=5)
    assert not should_checkpoint(3, 0, 399.0, 100.0, every_steps=10, every_minutes=5)
    assert not should_checkpoint(0, 0, 9999.0, 0.0, every_steps=1, every_minutes=1)
    assert not should_checkpoint(5, 0, 9999.0, 0.0, every_steps=0, every_minutes=0)


def test_hub_store_is_stub() -> None:
    with pytest.raises(NotImplementedError):
        HubCheckpointStore("PLACEHOLDER").latest_complete()


def test_preemption_handler_registers() -> None:
    if not hasattr(signal, "SIGTERM"):
        assert install_preemption_handler(lambda: None) is False
        return
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert install_preemption_handler(lambda: None) is True
    finally:
        signal.signal(signal.SIGTERM, previous)
