"""Split definition loading and validation."""

from pathlib import Path

import pytest

from siege.rungs import load_rungs
from siege.splits import SplitDefinition, load_split_definitions

REPO_CONFIG = Path(__file__).resolve().parent.parent / "configs" / "splits.yaml"


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "splits.yaml"
    path.write_text("splits:\n" + body, encoding="utf-8")
    return path


def split_yaml(name: str, rungs: str, seeds: str, tier: str = "null") -> str:
    return f"  {name}:\n    rungs: {rungs}\n    seed_range: {seeds}\n    tier: {tier}\n"


def test_repo_config_loads() -> None:
    defs = load_split_definitions(REPO_CONFIG)
    assert list(defs) == ["train", "val", "heldout_standard", "heldout_hard"]
    assert 4 in defs["heldout_hard"].rungs


def test_overlapping_seed_ranges_rejected(tmp_path: Path) -> None:
    path = write(
        tmp_path, split_yaml("train", "[1]", "[0, 5]") + split_yaml("val", "[1]", "[5, 9]")
    )
    with pytest.raises(ValueError, match="overlap"):
        load_split_definitions(path)


def test_eval_only_rung_rejected_in_train(tmp_path: Path) -> None:
    assert load_rungs()[4].eval_only
    path = write(tmp_path, split_yaml("train", "[1, 4]", "[0, 5]"))
    with pytest.raises(ValueError, match="eval-only"):
        load_split_definitions(path)


def test_eval_only_rung_allowed_in_heldout(tmp_path: Path) -> None:
    path = write(tmp_path, split_yaml("heldout_hard", "[4]", "[0, 5]", "T3"))
    assert load_split_definitions(path)["heldout_hard"].rungs == (4,)


def test_unknown_rung_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, split_yaml("train", "[99]", "[0, 5]"))
    with pytest.raises(ValueError, match="unknown rung"):
        load_split_definitions(path)


def test_bad_seed_range_rejected() -> None:
    with pytest.raises(ValueError):
        SplitDefinition(name="train", rungs=(1,), seed_range=(5, 1))


def test_wildcard_means_unrestricted() -> None:
    d = SplitDefinition.model_validate(
        {"name": "train", "rungs": [1], "seed_range": [0, 1], "partition": {"services": ["*"]}}
    )
    assert d.catalogue_partition().services is None


def test_explicit_ids_become_a_set() -> None:
    d = SplitDefinition.model_validate(
        {"name": "train", "rungs": [1], "seed_range": [0, 1], "partition": {"footholds": ["a"]}}
    )
    assert d.catalogue_partition().footholds == frozenset({"a"})


def test_wildcard_mixed_with_ids_rejected() -> None:
    with pytest.raises(ValueError):
        SplitDefinition.model_validate(
            {
                "name": "train",
                "rungs": [1],
                "seed_range": [0, 1],
                "partition": {"services": ["*", "a"]},
            }
        )
