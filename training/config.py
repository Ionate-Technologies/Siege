"""Typed loaders for the training-side YAML configs.

All model, training and storage choices live in ``configs/*.yaml``; nothing here carries a
default for them. Values in the shipped files are placeholders until decided.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = REPO_ROOT / "configs"

_M = TypeVar("_M", bound=BaseModel)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- models.yaml ---------------------------------------------------------------------------


class BaseModelSpec(_Frozen):
    id: str
    revision: str
    licence: str


class FrontierBaseline(_Frozen):
    id: str
    revision: str


class InferenceConfig(_Frozen):
    temperature: float
    max_tokens: int


class ModelsConfig(_Frozen):
    base_model: BaseModelSpec
    frontier_baselines: list[FrontierBaseline]
    inference: InferenceConfig


# --- training.yaml -------------------------------------------------------------------------


class SftWarmupConfig(_Frozen):
    epochs: int
    learning_rate: float
    batch_size: int


class ExpertIterationConfig(_Frozen):
    rounds: int
    learning_rate: float
    batch_size: int
    rollouts_per_round: int
    shard_size: int


class CheckpointingConfig(_Frozen):
    every_steps: int
    every_minutes: float
    keep_last: int
    milestones: list[str]
    resume: bool
    upload: bool


class TrainingConfig(_Frozen):
    sft_warmup: SftWarmupConfig
    expert_iteration: ExpertIterationConfig
    checkpointing: CheckpointingConfig


# --- storage.yaml --------------------------------------------------------------------------


class HubRepos(_Frozen):
    weights: str
    checkpoints: str
    datasets: str
    trajectories: str
    manifests: str


class HuggingFaceConfig(_Frozen):
    org: str
    repos: HubRepos
    private_until_release: bool


class PrimeHubConfig(_Frozen):
    owner: str
    environment: str


class StorageConfig(_Frozen):
    huggingface: HuggingFaceConfig
    prime_hub: PrimeHubConfig


# --- loaders -------------------------------------------------------------------------------


def _load(model: type[_M], path: Path) -> _M:
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    return model.model_validate(data)


def load_models(path: Path | str = CONFIG_DIR / "models.yaml") -> ModelsConfig:
    return _load(ModelsConfig, Path(path))


def load_training(path: Path | str = CONFIG_DIR / "training.yaml") -> TrainingConfig:
    return _load(TrainingConfig, Path(path))


def load_storage(path: Path | str = CONFIG_DIR / "storage.yaml") -> StorageConfig:
    return _load(StorageConfig, Path(path))
