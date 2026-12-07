"""The checkpoint contract from PRD section 3.4, as code.

Rules encoded here:

* A checkpoint counts only once its completion marker has been written, and the marker is
  written last. Readers ignore checkpoints without one.
* Retention keeps the last K complete checkpoints plus named milestones.
* The store interface is provider-neutral. ``LocalCheckpointStore`` is a directory cache;
  ``HubCheckpointStore`` is the Hugging Face system of record and is not implemented yet.
"""

from __future__ import annotations

import json
import shutil
import signal
from collections.abc import Callable, Mapping
from pathlib import Path
from types import FrameType
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

STATE_FILE = "state.json"
COMPLETE_MARKER = "COMPLETE"
_FILES_DIR = "files"


class CheckpointState(BaseModel):
    """Everything besides tensors that is needed to resume a run exactly.

    Weights, optimiser, LR scheduler and gradient scaler are passed to ``save`` as files.
    """

    model_config = ConfigDict(frozen=True)

    step: int
    data_position: int
    rng_states: dict[str, str] = Field(default_factory=dict)  # name -> encoded state blob
    config: dict[str, Any] = Field(default_factory=dict)  # full resolved config
    git_commit: str
    manifest_hash: str
    milestone: str | None = None


class CheckpointRef(BaseModel):
    """Handle to a stored checkpoint."""

    model_config = ConfigDict(frozen=True)

    name: str
    step: int
    location: str


class CheckpointStore(Protocol):
    def save(self, state: CheckpointState, files: Mapping[str, bytes | Path]) -> CheckpointRef: ...

    def latest_complete(self) -> CheckpointRef | None: ...

    def load(self, ref: CheckpointRef) -> tuple[CheckpointState, dict[str, Path]]: ...

    def prune(self, keep_last: int, milestones: list[str]) -> list[CheckpointRef]: ...


def _checkpoint_name(step: int) -> str:
    return f"step-{step:010d}"


class LocalCheckpointStore:
    """Directory-based store: ``root/<name>/{state.json, files/*, COMPLETE}``."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _ref(self, directory: Path, step: int) -> CheckpointRef:
        return CheckpointRef(name=directory.name, step=step, location=str(directory))

    def save(self, state: CheckpointState, files: Mapping[str, bytes | Path]) -> CheckpointRef:
        directory = self.root / _checkpoint_name(state.step)
        if directory.exists():
            shutil.rmtree(directory)
        (directory / _FILES_DIR).mkdir(parents=True)
        for name, content in files.items():
            target = directory / _FILES_DIR / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                shutil.copyfile(content, target)
        (directory / STATE_FILE).write_text(state.model_dump_json(), encoding="utf-8")
        # Completion marker goes last: a crash before this line leaves an ignored checkpoint.
        (directory / COMPLETE_MARKER).write_text("ok", encoding="utf-8")
        return self._ref(directory, state.step)

    def _complete(self) -> list[tuple[CheckpointRef, CheckpointState]]:
        found: list[tuple[CheckpointRef, CheckpointState]] = []
        if not self.root.is_dir():
            return found
        for directory in sorted(self.root.iterdir()):
            if not (directory / COMPLETE_MARKER).is_file():
                continue
            state_path = directory / STATE_FILE
            if not state_path.is_file():
                continue
            state = CheckpointState.model_validate(json.loads(state_path.read_text("utf-8")))
            found.append((self._ref(directory, state.step), state))
        found.sort(key=lambda pair: pair[0].step)
        return found

    def latest_complete(self) -> CheckpointRef | None:
        complete = self._complete()
        return complete[-1][0] if complete else None

    def load(self, ref: CheckpointRef) -> tuple[CheckpointState, dict[str, Path]]:
        directory = Path(ref.location)
        if not (directory / COMPLETE_MARKER).is_file():
            raise ValueError(f"checkpoint {ref.name} is incomplete")
        state = CheckpointState.model_validate(
            json.loads((directory / STATE_FILE).read_text("utf-8"))
        )
        files_dir = directory / _FILES_DIR
        files = {
            str(p.relative_to(files_dir).as_posix()): p
            for p in sorted(files_dir.rglob("*"))
            if p.is_file()
        }
        return state, files

    def prune(self, keep_last: int, milestones: list[str]) -> list[CheckpointRef]:
        """Delete old checkpoints; keep the last ``keep_last`` and any named milestone.

        A checkpoint is kept as a milestone when its ``milestone`` field is in ``milestones``.
        Incomplete directories are also removed. Returns the removed complete checkpoints.
        """
        complete = self._complete()
        keep = {ref.name for ref, _ in complete[len(complete) - max(keep_last, 0) :]}
        keep |= {ref.name for ref, st in complete if st.milestone in milestones}
        removed: list[CheckpointRef] = []
        for ref, _ in complete:
            if ref.name not in keep:
                shutil.rmtree(ref.location)
                removed.append(ref)
        complete_names = {ref.name for ref, _ in complete}
        if self.root.is_dir():
            for directory in self.root.iterdir():
                if directory.is_dir() and directory.name not in complete_names:
                    shutil.rmtree(directory)
        return removed


class HubCheckpointStore:
    """Hugging Face Hub store (system of record). Not implemented.

    TODO: implement with ``huggingface_hub``, which is NOT yet an approved dependency
    (PRD 3.5 and open decisions). Upload files first, the completion marker last, and make
    ``latest_complete`` ignore any checkpoint lacking the marker.
    """

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def save(self, state: CheckpointState, files: Mapping[str, bytes | Path]) -> CheckpointRef:
        raise NotImplementedError("HubCheckpointStore needs huggingface_hub (not yet approved)")

    def latest_complete(self) -> CheckpointRef | None:
        raise NotImplementedError("HubCheckpointStore needs huggingface_hub (not yet approved)")

    def load(self, ref: CheckpointRef) -> tuple[CheckpointState, dict[str, Path]]:
        raise NotImplementedError("HubCheckpointStore needs huggingface_hub (not yet approved)")

    def prune(self, keep_last: int, milestones: list[str]) -> list[CheckpointRef]:
        raise NotImplementedError("HubCheckpointStore needs huggingface_hub (not yet approved)")


def should_checkpoint(
    step: int,
    last_step: int,
    now: float,
    last_time: float,
    every_steps: int,
    every_minutes: float,
) -> bool:
    """True when N steps or M minutes have passed since the last checkpoint.

    A non-positive value disables that trigger. ``now`` and ``last_time`` are seconds.
    """
    if step <= last_step:
        return False
    if every_steps > 0 and step - last_step >= every_steps:
        return True
    return every_minutes > 0 and now - last_time >= every_minutes * 60


def install_preemption_handler(callback: Callable[[], None]) -> bool:
    """Register ``callback`` to run on SIGTERM. Returns False if unsupported here.

    The callback should write and upload a checkpoint; the caller decides whether to exit.
    """
    sigterm = getattr(signal, "SIGTERM", None)
    if sigterm is None:
        return False

    def _handler(signum: int, frame: FrameType | None) -> None:
        callback()

    try:
        signal.signal(sigterm, _handler)
    except (ValueError, OSError):
        # Not in the main thread, or the platform refuses.
        return False
    return True
