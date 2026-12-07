"""Freezing manifests to disk and checking they still reproduce and stay disjoint."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import ValidationError

from siege.catalog.registry import Catalog
from siege.rungs import RungConfig
from siege.splits.definitions import SplitDefinition
from siege.splits.manifest import Manifest, build_manifest

__all__ = [
    "MANIFEST_DIR",
    "check_disjoint",
    "check_manifest",
    "manifest_path",
    "read_manifest",
    "write_manifest",
]

MANIFEST_DIR = Path(__file__).parent / "manifests"
"""Packaged frozen manifests."""


def manifest_path(directory: Path, split: str) -> Path:
    return directory / f"{split}.json"


def write_manifest(path: Path, manifest: Manifest) -> None:
    """Write deterministic JSON: sorted keys, 2-space indent, trailing newline.

    The file carries `manifest_hash` alongside the manifest fields so tampering is detectable.
    """
    payload = {**manifest.model_dump(mode="json"), "manifest_hash": manifest.manifest_hash()}
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def read_manifest(path: Path) -> Manifest:
    """Read a manifest file. Raise `ValueError` if it is invalid or its hash does not match."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        recorded = payload.pop("manifest_hash", None)
        manifest = Manifest.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError, AttributeError) as error:
        raise ValueError(f"{path}: cannot read manifest: {error}") from error
    if recorded != manifest.manifest_hash():
        raise ValueError(f"{path}: manifest_hash does not match contents (edited by hand?)")
    return manifest


def check_manifest(
    path: Path,
    definition: SplitDefinition,
    catalog: Catalog,
    rungs: Mapping[int, RungConfig],
) -> list[str]:
    """Differences between the frozen file and a fresh rebuild; empty means reproducible."""
    if not path.is_file():
        return [f"{path}: frozen manifest is missing"]
    try:
        frozen = read_manifest(path)
    except ValueError as error:
        return [str(error)]
    fresh = build_manifest(definition, catalog, rungs)
    diffs: list[str] = []
    for field in ("split", "catalog_fingerprint", "rungs_fingerprint", "definition"):
        old, new = getattr(frozen, field), getattr(fresh, field)
        if old != new:
            diffs.append(f"{path.name}: {field} differs (frozen {old!r}, rebuilt {new!r})")
    old_tasks = {t.task_id: t for t in frozen.tasks}
    new_tasks = {t.task_id: t for t in fresh.tasks}
    for tid in sorted(old_tasks.keys() - new_tasks.keys()):
        diffs.append(f"{path.name}: task {tid} is frozen but no longer generated")
    for tid in sorted(new_tasks.keys() - old_tasks.keys()):
        diffs.append(f"{path.name}: task {tid} is generated but missing from the frozen file")
    for tid in sorted(old_tasks.keys() & new_tasks.keys()):
        a, b = old_tasks[tid], new_tasks[tid]
        if a.spec_hash != b.spec_hash:
            diffs.append(
                f"{path.name}: task {tid} spec_hash changed "
                f"({a.spec_hash[:12]} -> {b.spec_hash[:12]})"
            )
        elif a.model_dump(exclude={"admitted"}) != b.model_dump(exclude={"admitted"}):
            diffs.append(f"{path.name}: task {tid} fields differ")
    if {s.task_id: s for s in frozen.skipped} != {s.task_id: s for s in fresh.skipped}:
        diffs.append(f"{path.name}: skipped tasks differ from a fresh rebuild")
    return diffs


def check_disjoint(manifests: Iterable[Manifest]) -> list[str]:
    """Leakage check: no (rung, seed) or spec_hash may appear in two splits."""
    by_key: dict[tuple[int, int], str] = {}
    by_hash: dict[str, str] = {}
    problems: list[str] = []
    for manifest in manifests:
        for task in manifest.tasks:
            key = (task.rung, task.seed)
            other = by_key.setdefault(key, manifest.split)
            if other != manifest.split:
                problems.append(
                    f"rung {task.rung} seed {task.seed} appears in {other} and {manifest.split}"
                )
            other = by_hash.setdefault(task.spec_hash, manifest.split)
            if other != manifest.split:
                problems.append(
                    f"spec_hash {task.spec_hash[:12]} ({task.task_id}) appears in "
                    f"{other} and {manifest.split}"
                )
    return problems
