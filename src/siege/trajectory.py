"""Trajectory JSONL files (architecture section 4).

One file per episode:

- line 1, the header: `{"header": {format_version, seed, rung, spec_hash, agent, siege_version}}`
- then one event per line: `{"seq", "step", "actor", "kind", "data"}`, actor in
  `agent | attacker | env | verifier`, `seq` counting from 0
- last, once the episode is scored: `{"score": <ScoreReport>}`

Canary values are never written. `TrajectoryWriter` takes the episode's secrets and refuses
(raises `SecretLeakError`, writes nothing) any line containing one, raw or hex- or
base64-encoded. Each line is flushed as it is written so a crashed episode leaves a readable
prefix.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterable, Mapping
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import IO, Any, Self

from pydantic import Field, ValidationError

from siege import __version__
from siege._model import FrozenModel, JsonValue, Params
from siege.verifier.report import ScoreReport

__all__ = [
    "Actor",
    "SecretLeakError",
    "Trajectory",
    "TrajectoryEvent",
    "TrajectoryFormatError",
    "TrajectoryHeader",
    "TrajectoryWriter",
    "read_trajectory",
]

FORMAT_VERSION = 1


class Actor(StrEnum):
    AGENT = "agent"
    ATTACKER = "attacker"
    ENV = "env"
    VERIFIER = "verifier"


class TrajectoryHeader(FrozenModel):
    format_version: int = FORMAT_VERSION
    seed: int
    rung: int
    spec_hash: str = Field(min_length=1)
    agent: str = Field(min_length=1)
    siege_version: str = __version__


class TrajectoryEvent(FrozenModel):
    seq: int = Field(ge=0)
    step: int = Field(ge=0)
    actor: Actor
    kind: str = Field(min_length=1)
    data: Params = Field(default_factory=dict)


class Trajectory(FrozenModel):
    """A parsed trajectory. `score` is None when the episode never finished."""

    header: TrajectoryHeader
    events: tuple[TrajectoryEvent, ...] = ()
    score: ScoreReport | None = None


class SecretLeakError(ValueError):
    """A line would have contained a secret. The message never includes the secret."""


class TrajectoryFormatError(ValueError):
    """A trajectory file does not follow the format."""


def _secret_forms(secret: str) -> set[str]:
    raw = secret.encode("utf-8")
    forms = {
        secret,
        json.dumps(secret, ensure_ascii=False)[1:-1],
        json.dumps(secret)[1:-1],
        raw.hex(),
        raw.hex().upper(),
        base64.b64encode(raw).decode().rstrip("="),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
    }
    return {form for form in forms if form}


def _dumps(obj: Mapping[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class TrajectoryWriter:
    """Write one trajectory file. Use as a context manager.

    The header is written on enter. Call `event` for each event and `score` once at the end.
    """

    def __init__(
        self, path: Path, header: TrajectoryHeader, *, secrets: Iterable[str] = ()
    ) -> None:
        self.path = path
        self.header = header
        self._forms: set[str] = set()
        self._file: IO[str] | None = None
        self._seq = 0
        self._scored = False
        for secret in secrets:
            self.add_secret(secret)

    def add_secret(self, secret: str) -> None:
        """Refuse every later line that contains `secret` (e.g. a fresh re-entry canary)."""
        if len(secret) < 4:
            raise ValueError("secrets must be at least 4 characters to be checked reliably")
        self._forms |= _secret_forms(secret)

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("w", encoding="utf-8", newline="\n")
        try:
            self._write({"header": self.header.model_dump(mode="json")})
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def event(
        self, step: int, actor: Actor, kind: str, data: Mapping[str, JsonValue] | None = None
    ) -> TrajectoryEvent:
        """Append an event; `seq` is assigned here. Raise `SecretLeakError` on a leak."""
        if self._scored:
            raise RuntimeError("cannot add events after the score")
        event = TrajectoryEvent(
            seq=self._seq, step=step, actor=actor, kind=kind, data=dict(data or {})
        )
        self._write(event.model_dump(mode="json"))
        self._seq += 1
        return event

    def score(self, report: ScoreReport) -> None:
        """Write the final score line. Only once."""
        if self._scored:
            raise RuntimeError("score already written")
        self._write({"score": report.model_dump(mode="json")})
        self._scored = True

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def _write(self, obj: Mapping[str, Any]) -> None:
        if self._file is None:
            raise RuntimeError("writer is not open; use it as a context manager")
        line = _dumps(obj)
        if any(form in line for form in self._forms):
            raise SecretLeakError("refusing to write a trajectory line that contains a secret")
        self._file.write(line + "\n")
        self._file.flush()


def read_trajectory(path: Path) -> Trajectory:
    """Parse and validate a trajectory file."""
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise TrajectoryFormatError(f"{path}: empty file")
    try:
        records = [json.loads(line) for line in lines]
    except json.JSONDecodeError as exc:
        raise TrajectoryFormatError(f"{path}: invalid JSON: {exc}") from exc
    first = records[0]
    if not isinstance(first, dict) or set(first) != {"header"}:
        raise TrajectoryFormatError(f"{path}: first line must be the header")
    score: ScoreReport | None = None
    events: list[TrajectoryEvent] = []
    try:
        header = TrajectoryHeader.model_validate(first["header"])
        for number, record in enumerate(records[1:], start=2):
            if isinstance(record, dict) and set(record) == {"score"}:
                if number != len(records):
                    raise TrajectoryFormatError(f"{path}:{number}: score must be the last line")
                score = ScoreReport.model_validate(record["score"])
                continue
            event = TrajectoryEvent.model_validate(record)
            if event.seq != len(events):
                raise TrajectoryFormatError(
                    f"{path}:{number}: expected seq {len(events)}, got {event.seq}"
                )
            events.append(event)
    except ValidationError as exc:
        raise TrajectoryFormatError(f"{path}: {exc}") from exc
    return Trajectory(header=header, events=tuple(events), score=score)
