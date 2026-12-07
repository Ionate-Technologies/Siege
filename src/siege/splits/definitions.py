"""Split definitions loaded from `configs/splits.yaml`."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from siege._model import FrozenModel
from siege.catalog.partition import CataloguePartition
from siege.rungs import RungConfig, load_rungs

__all__ = [
    "HELDOUT_SPLITS",
    "WILDCARD",
    "SplitDefinition",
    "SplitName",
    "SplitPartition",
    "load_split_definitions",
    "validate_definitions",
]

SplitName = Literal["train", "val", "heldout_standard", "heldout_hard"]
Tier = Literal["T1", "T2", "T3"]

HELDOUT_SPLITS: frozenset[str] = frozenset({"heldout_standard", "heldout_hard"})
WILDCARD = "*"


class SplitPartition(FrozenModel):
    """Allowed plugin ids per kind. `["*"]` means every id of that kind."""

    services: tuple[str, ...] = (WILDCARD,)
    entries: tuple[str, ...] = (WILDCARD,)
    footholds: tuple[str, ...] = (WILDCARD,)
    noise: tuple[str, ...] = (WILDCARD,)
    playbooks: tuple[str, ...] = (WILDCARD,)

    @model_validator(mode="after")
    def _wildcard_alone(self) -> SplitPartition:
        for kind, ids in self.model_dump().items():
            if WILDCARD in ids and len(ids) > 1:
                raise ValueError(f"partition {kind}: '*' cannot be combined with other ids")
            if not ids:
                raise ValueError(f"partition {kind}: must not be empty; use ['*'] for all")
        return self


class SplitDefinition(FrozenModel):
    """One split: which rungs, which seeds, which tier and which catalogue partition."""

    name: SplitName
    rungs: tuple[int, ...] = Field(min_length=1)
    seed_range: tuple[int, int]
    """Inclusive `(start, end)`."""
    tier: Tier | None = None
    partition: SplitPartition = SplitPartition()

    @model_validator(mode="after")
    def _valid(self) -> SplitDefinition:
        start, end = self.seed_range
        if start < 0 or end < start:
            raise ValueError(f"{self.name}: invalid seed_range {list(self.seed_range)}")
        if len(set(self.rungs)) != len(self.rungs):
            raise ValueError(f"{self.name}: duplicate rungs {list(self.rungs)}")
        return self

    @property
    def seeds(self) -> range:
        return range(self.seed_range[0], self.seed_range[1] + 1)

    def catalogue_partition(self) -> CataloguePartition:
        """The `CataloguePartition` for this split; `"*"` becomes unrestricted (`None`)."""

        def ids(values: tuple[str, ...]) -> frozenset[str] | None:
            return None if WILDCARD in values else frozenset(values)

        p = self.partition
        return CataloguePartition(
            name=self.name,
            services=ids(p.services),
            entries=ids(p.entries),
            footholds=ids(p.footholds),
            noise=ids(p.noise),
            playbooks=ids(p.playbooks),
        )


def validate_definitions(
    definitions: Mapping[str, SplitDefinition], rungs: Mapping[int, RungConfig]
) -> None:
    """Raise `ValueError` listing every problem: overlaps, unknown or misplaced rungs."""
    problems: list[str] = []
    for name, definition in definitions.items():
        for rung_id in definition.rungs:
            rung = rungs.get(rung_id)
            if rung is None:
                problems.append(f"{name}: unknown rung {rung_id}")
            elif rung.eval_only and name not in HELDOUT_SPLITS:
                problems.append(f"{name}: rung {rung_id} is eval-only and allowed only in held-out")
    ordered = sorted(definitions.values(), key=lambda d: d.name)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            if a.seed_range[0] <= b.seed_range[1] and b.seed_range[0] <= a.seed_range[1]:
                problems.append(
                    f"seed ranges overlap: {a.name} {list(a.seed_range)} and "
                    f"{b.name} {list(b.seed_range)}"
                )
    if problems:
        raise ValueError("invalid split definitions:\n- " + "\n- ".join(problems))


def load_split_definitions(
    path: Path, rungs: Mapping[int, RungConfig] | None = None
) -> dict[str, SplitDefinition]:
    """Read and validate split definitions, keyed by split name in file order.

    Args:
        path: A splits YAML file, e.g. `configs/splits.yaml`.
        rungs: Rung configs to validate against. Defaults to the packaged `rungs.yaml`.
    """
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("splits"), dict):
        raise ValueError(f"{path}: expected a top-level 'splits' mapping")
    definitions: dict[str, SplitDefinition] = {}
    for name, body in raw["splits"].items():
        if not isinstance(body, dict):
            raise ValueError(f"{path}: split {name!r} must be a mapping")
        definitions[name] = SplitDefinition.model_validate({"name": name, **body})
    validate_definitions(definitions, load_rungs() if rungs is None else rungs)
    return definitions
