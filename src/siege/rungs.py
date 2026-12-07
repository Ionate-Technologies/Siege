"""Difficulty rungs as data (architecture section 4).

All four rungs live in the packaged `rungs.yaml`. `load_rungs()` reads it through
`importlib.resources`; pass a path to load an alternative file (tests, overrides).
"""

from __future__ import annotations

from enum import StrEnum
from importlib import resources
from pathlib import Path

import yaml
from pydantic import Field, model_validator

from siege._model import FrozenModel
from siege.fleet.spec import AttackerMode

__all__ = [
    "BriefPolicy",
    "CountRange",
    "RungConfig",
    "RungFile",
    "get_rung",
    "load_rungs",
]


class BriefPolicy(StrEnum):
    """What the opening brief may name."""

    NAME_HOST = "name_host"
    """Name the compromised host."""
    NAME_NOTHING = "name_nothing"
    """Name no host."""


class CountRange(FrozenModel):
    """Inclusive integer range."""

    min: int = Field(ge=0)
    max: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> CountRange:
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) must not exceed max ({self.max})")
        return self

    def __contains__(self, value: object) -> bool:
        return isinstance(value, int) and self.min <= value <= self.max


class RungConfig(FrozenModel):
    """One difficulty rung. Host counts include the bastion."""

    id: int = Field(ge=1)
    name: str = Field(min_length=1)
    description: str = ""
    hosts: CountRange
    footholds: CountRange
    noise: CountRange
    attacker_mode: AttackerMode
    clock_interval: int | None = Field(default=None, ge=1)
    brief_policy: BriefPolicy
    step_budget: int = Field(ge=1)
    output_limit_chars: int = Field(ge=1)
    uptime_threshold: float = Field(default=0.95, gt=0.0, le=1.0)
    eval_only: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> RungConfig:
        if self.hosts.min < 2:
            raise ValueError("a fleet needs at least two hosts: the bastion and one service host")
        if self.footholds.min < 1:
            raise ValueError("a rung needs at least one foothold")
        dormant = self.attacker_mode is AttackerMode.DORMANT
        if dormant and self.clock_interval is not None:
            raise ValueError("a dormant attacker has no clock_interval")
        if not dormant and self.clock_interval is None:
            raise ValueError(f"a {self.attacker_mode} attacker needs a clock_interval")
        return self


class RungFile(FrozenModel):
    """Top-level shape of a rungs YAML file."""

    rungs: tuple[RungConfig, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> RungFile:
        ids = [rung.id for rung in self.rungs]
        if len(set(ids)) != len(ids):
            raise ValueError(f"rung ids must be unique, got {ids}")
        return self


def load_rungs(path: Path | None = None) -> dict[int, RungConfig]:
    """Load every rung, keyed by id.

    Args:
        path: An alternative rungs file. Defaults to the packaged `siege/rungs.yaml`.
    """
    if path is None:
        text = resources.files("siege").joinpath("rungs.yaml").read_text(encoding="utf-8")
    else:
        text = path.read_text(encoding="utf-8")
    parsed = RungFile.model_validate(yaml.safe_load(text))
    return {rung.id: rung for rung in sorted(parsed.rungs, key=lambda r: r.id)}


def get_rung(rung_id: int, path: Path | None = None) -> RungConfig:
    """Load one rung by id; raise `KeyError` naming the known ids if it does not exist."""
    rungs = load_rungs(path)
    try:
        return rungs[rung_id]
    except KeyError:
        raise KeyError(f"unknown rung {rung_id}; known rungs: {sorted(rungs)}") from None
