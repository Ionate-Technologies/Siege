"""Manifest building: determinism, skipped tasks and admission."""

from siege.catalog.registry import load_catalog
from siege.rungs import load_rungs
from siege.splits import SplitDefinition, build_manifest, task_id

CATALOG = load_catalog()
RUNGS = load_rungs()


def definition(rungs: tuple[int, ...] = (1, 2), seeds: tuple[int, int] = (0, 2)) -> SplitDefinition:
    return SplitDefinition(name="train", rungs=rungs, seed_range=seeds)


def test_task_id_format() -> None:
    assert task_id(1, 42) == "r1-s42"


def test_manifest_is_deterministic() -> None:
    a = build_manifest(definition(), CATALOG, RUNGS)
    b = build_manifest(definition(), CATALOG, RUNGS)
    assert a.manifest_hash() == b.manifest_hash()
    assert a.canonical_json() == b.canonical_json()


def test_hash_changes_with_definition() -> None:
    a = build_manifest(definition(seeds=(0, 2)), CATALOG, RUNGS)
    b = build_manifest(definition(seeds=(0, 3)), CATALOG, RUNGS)
    assert a.manifest_hash() != b.manifest_hash()


def test_rung_one_tasks_are_generated() -> None:
    m = build_manifest(definition(rungs=(1,)), CATALOG, RUNGS)
    assert [t.task_id for t in m.tasks] == ["r1-s0", "r1-s1", "r1-s2"]
    assert all(len(t.spec_hash) == 64 and t.admitted is None for t in m.tasks)
    assert not m.skipped


def test_unsatisfiable_rungs_are_skipped_with_reason() -> None:
    m = build_manifest(definition(rungs=(1, 3)), CATALOG, RUNGS)
    assert {t.rung for t in m.tasks} == {1}
    assert [s.task_id for s in m.skipped] == ["r3-s0", "r3-s1", "r3-s2"]
    assert all("cannot satisfy rung 3" in s.reason for s in m.skipped)


def test_admitted_comes_from_mapping() -> None:
    m = build_manifest(
        definition(rungs=(1,)), CATALOG, RUNGS, admitted={(1, 0): True, (1, 1): False}
    )
    assert [t.admitted for t in m.tasks] == [True, False, None]
