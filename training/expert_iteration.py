"""Expert iteration (PRD Phase 5). Documented stub.

Each round: roll out the current model on train-split tasks, keep the episodes that scored
reward 1, fine-tune on them, then repeat. Validation uses the val split only.

No training framework is imported here; none is approved yet.
"""

from __future__ import annotations

from pathlib import Path

from training.config import CONFIG_DIR, load_models, load_storage, load_training


def main(config_path: Path | str = CONFIG_DIR / "training.yaml") -> None:
    cfg = load_training(config_path)
    models = load_models(Path(config_path).parent / "models.yaml")
    storage = load_storage(Path(config_path).parent / "storage.yaml")
    ei = cfg.expert_iteration
    del models, storage, ei  # used by the TODOs below

    # TODO: build the checkpoint store and resume from latest_complete() by default. The
    #       checkpoint state records the round and the shard index as well as the step.
    # TODO: install_preemption_handler(...) to checkpoint on SIGTERM.
    # for round in range(ei.rounds):
    #     TODO: split the round's rollouts into shards of ei.shard_size episodes.
    #     for shard in shards (skip shards already uploaded, so a preempted round resumes
    #     at the next shard):
    #         TODO: roll out on train tasks with the current model.
    #         TODO: upload the shard's trajectories to the Hub before moving on.
    #     TODO: keep only episodes with reward 1.
    #     TODO: fine-tune on the kept episodes; checkpoint every N steps / M minutes.
    #     TODO: evaluate on the val split; round selection and early stopping use val only.
    #     TODO: save a milestone checkpoint at the end of the round.
    raise NotImplementedError("Expert iteration needs a training framework (not yet approved)")


if __name__ == "__main__":
    main()
