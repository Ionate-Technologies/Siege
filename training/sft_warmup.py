"""Warm-up supervised fine-tuning (PRD Phase 5). Documented stub.

Input: reference and successful baseline trajectories on train-split tasks (a Hub dataset).
Output: a fine-tuned base model, checkpointed per PRD section 3.4.

No training framework is imported here; none is approved yet.
"""

from __future__ import annotations

from pathlib import Path

from training.config import CONFIG_DIR, load_models, load_storage, load_training


def main(config_path: Path | str = CONFIG_DIR / "training.yaml") -> None:
    cfg = load_training(config_path)
    models = load_models(Path(config_path).parent / "models.yaml")
    storage = load_storage(Path(config_path).parent / "storage.yaml")
    ckpt = cfg.checkpointing
    del models, storage, ckpt  # used by the TODOs below

    # TODO: build the checkpoint store (HubCheckpointStore when ckpt.upload, else local).
    # TODO: resume by default. Ask the store for latest_complete(); if found, restore weights,
    #       optimiser, LR scheduler, gradient scaler, RNG states, step and data position, and
    #       continue. Starting from scratch needs an explicit flag, not a config default.
    # TODO: install_preemption_handler(...) so SIGTERM writes and uploads a checkpoint.
    # TODO: load the warm-up dataset from the Hub and tokenise it.
    # TODO: loop over steps. After each step, should_checkpoint(...) decides whether to
    #       save; on save, upload and then prune(keep_last, milestones). Mark the end of the
    #       stage as a milestone.
    raise NotImplementedError("SFT warm-up needs a training framework (not yet approved)")


if __name__ == "__main__":
    main()
