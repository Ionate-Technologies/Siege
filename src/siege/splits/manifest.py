"""Task manifests: the frozen list of tasks in a split."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

from siege._model import FrozenModel
from siege.catalog.registry import Catalog, PluginKind
from siege.fleet.generator import CatalogueTooSmallError, generate_fleet
from siege.rungs import RungConfig
from siege.splits.definitions import SplitDefinition, SplitName, Tier

__all__ = [
    "Manifest",
    "SkippedTask",
    "TaskRef",
    "apply_admissions",
    "build_manifest",
    "catalog_fingerprint",
    "rungs_fingerprint",
    "task_id",
]

MANIFEST_FORMAT_VERSION = 1


def task_id(rung: int, seed: int) -> str:
    """Stable task id, e.g. `r1-s42`."""
    return f"r{rung}-s{seed}"


def _sha256_json(value: object) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def catalog_fingerprint(catalog: Catalog) -> str:
    """Hash of the plugin ids and implemented flags per kind: changes when the catalogue does."""
    shape = {
        kind.value: {
            plugin_id: catalog.registry(kind).spec(plugin_id).implemented
            for plugin_id in catalog.registry(kind)
        }
        for kind in PluginKind
    }
    return _sha256_json(shape)


def rungs_fingerprint(rungs: Mapping[int, RungConfig]) -> str:
    """Hash of every rung config: changes when a rung's parameters do."""
    return _sha256_json({str(k): v.model_dump(mode="json") for k, v in sorted(rungs.items())})


class TaskRef(FrozenModel):
    """One generated task of a split."""

    task_id: str
    seed: int
    rung: int
    split: SplitName
    tier: Tier | None
    spec_hash: str
    admitted: bool | None = None
    """Gate verdict; `None` until a gates report is applied."""


class SkippedTask(FrozenModel):
    """A (rung, seed) the catalogue could not generate, with the reason."""

    task_id: str
    seed: int
    rung: int
    reason: str


class Manifest(FrozenModel):
    """Tasks of one split plus what they were built from."""

    format_version: int = MANIFEST_FORMAT_VERSION
    split: SplitName
    catalog_fingerprint: str
    rungs_fingerprint: str
    definition: SplitDefinition
    tasks: tuple[TaskRef, ...]
    skipped: tuple[SkippedTask, ...] = ()

    def canonical_json(self) -> str:
        """Canonical JSON: sorted keys, no insignificant whitespace."""
        return json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    def manifest_hash(self) -> str:
        """Hex sha256 of `canonical_json()`."""
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def build_manifest(
    definition: SplitDefinition,
    catalog: Catalog,
    rungs: Mapping[int, RungConfig],
    admitted: Mapping[tuple[int, int], bool] | None = None,
) -> Manifest:
    """Generate every (rung, seed) of `definition` and record spec hashes.

    Tasks the catalogue cannot yet satisfy go to `skipped` instead of failing the build.
    `admitted` maps `(rung, seed)` to a gate verdict; unlisted tasks stay `None`.
    """
    partition = definition.catalogue_partition()
    tasks: list[TaskRef] = []
    skipped: list[SkippedTask] = []
    for rung_id in sorted(definition.rungs):
        for seed in definition.seeds:
            tid = task_id(rung_id, seed)
            try:
                spec = generate_fleet(seed, rungs[rung_id], catalog, partition)
            except CatalogueTooSmallError as error:
                skipped.append(SkippedTask(task_id=tid, seed=seed, rung=rung_id, reason=str(error)))
                continue
            tasks.append(
                TaskRef(
                    task_id=tid,
                    seed=seed,
                    rung=rung_id,
                    split=definition.name,
                    tier=definition.tier,
                    spec_hash=spec.spec_hash(),
                    admitted=None if admitted is None else admitted.get((rung_id, seed)),
                )
            )
    return Manifest(
        split=definition.name,
        catalog_fingerprint=catalog_fingerprint(catalog),
        rungs_fingerprint=rungs_fingerprint(rungs),
        definition=definition,
        tasks=tuple(tasks),
        skipped=tuple(skipped),
    )


def apply_admissions(
    manifest: Manifest, verdicts: Mapping[tuple[int, int], tuple[bool, str]]
) -> tuple[Manifest, list[str]]:
    """Set each task's `admitted` from gate verdicts `(rung, seed) -> (admitted, spec_hash)`.

    A verdict applies only to the exact fleet it was made for: when its spec hash differs from
    the task's (another catalogue, partition or generator), the task stays unadmitted (`None`)
    and the mismatch is returned as a problem. Tasks without a verdict are left as they are.
    """
    tasks: list[TaskRef] = []
    problems: list[str] = []
    for task in manifest.tasks:
        verdict = verdicts.get((task.rung, task.seed))
        if verdict is None:
            tasks.append(task)
            continue
        admitted, spec_hash = verdict
        if spec_hash != task.spec_hash:
            problems.append(
                f"{manifest.split}/{task.task_id}: gates report is for spec {spec_hash[:12]}, "
                f"the task is {task.spec_hash[:12]}; left unadmitted"
            )
            tasks.append(task.model_copy(update={"admitted": None}))
        else:
            tasks.append(task.model_copy(update={"admitted": admitted}))
    return manifest.model_copy(update={"tasks": tuple(tasks)}), problems
