"""Every shipped config file parses into its model."""

from __future__ import annotations

import itertools
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from training.config import load_models, load_storage, load_training  # noqa: E402


def test_models_parses() -> None:
    cfg = load_models()
    assert cfg.base_model.id.startswith("PLACEHOLDER")
    assert cfg.frontier_baselines


def test_training_parses() -> None:
    cfg = load_training()
    assert cfg.checkpointing.resume is True
    assert cfg.checkpointing.upload is True


def test_storage_parses() -> None:
    cfg = load_storage()
    assert cfg.huggingface.private_until_release is True


def test_splits_shape() -> None:
    data: dict[str, Any] = yaml.safe_load((ROOT / "configs" / "splits.yaml").read_text("utf-8"))
    splits = data["splits"]
    assert list(splits) == ["train", "val", "heldout_standard", "heldout_hard"]
    ranges = []
    for name, split in splits.items():
        assert set(split["partition"]) == {"services", "entries", "footholds", "playbooks"}
        start, end = split["seed_range"]
        assert start <= end
        ranges.append((start, end))
        if name != "heldout_hard":
            assert 4 not in split["rungs"]
    assert 4 in splits["heldout_hard"]["rungs"]
    ranges.sort()
    for (_, e1), (s2, _) in itertools.pairwise(ranges):
        assert e1 < s2
