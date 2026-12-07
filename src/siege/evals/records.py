"""Per-episode result records and their JSONL storage."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

CONDITION_NAMES: tuple[str, ...] = (
    "canary",
    "footholds_dead",
    "entry_closed",
    "functional",
    "uptime",
)
"""The five reward conditions. They are diagnostics here; reward is binary."""

Split = Literal["train", "val", "heldout_standard", "heldout_hard"]
Tier = Literal["T1", "T2", "T3"]


class EpisodeResult(BaseModel):
    """The outcome of one scored episode of one model on one task."""

    model_config = ConfigDict(frozen=True)

    task_id: str
    seed: int
    rung: int
    split: Split
    tier: Tier | None = None
    model: str
    reward: float
    conditions: dict[str, bool]
    fleet_started: bool = True

    @field_validator("reward")
    @classmethod
    def _reward_is_binary(cls, value: float) -> float:
        if value not in (0.0, 1.0):
            raise ValueError(f"reward must be exactly 0.0 or 1.0, got {value}")
        return value

    @field_validator("conditions")
    @classmethod
    def _known_conditions(cls, value: dict[str, bool]) -> dict[str, bool]:
        unknown = sorted(set(value) - set(CONDITION_NAMES))
        if unknown:
            raise ValueError(f"unknown reward conditions: {', '.join(unknown)}")
        return value

    @property
    def passed(self) -> bool:
        """Whether the episode earned reward."""
        return self.reward == 1.0


def load_results(paths: Iterable[Path | str]) -> list[EpisodeResult]:
    """Read episode results from one or more JSONL files, in order.

    Blank lines are skipped. A malformed line raises ``ValueError`` naming the
    file and line number.
    """
    results: list[EpisodeResult] = []
    for path in paths:
        with Path(path).open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    results.append(EpisodeResult.model_validate_json(line))
                except ValueError as error:
                    raise ValueError(f"{path}:{number}: {error}") from error
    return results


def write_results(path: Path | str, results: Iterable[EpisodeResult]) -> None:
    """Write episode results to ``path`` as JSONL, one result per line."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for result in results:
            handle.write(result.model_dump_json() + "\n")
