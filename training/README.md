# training

Training code for the Siege defender model (PRD Phase 5). Most of it is a stub for now.

## What is here

- `config.py`: pydantic models and loaders for `configs/models.yaml`, `configs/training.yaml`
  and `configs/storage.yaml`. All values in those files are placeholders until decided.
- `checkpointing.py`: the checkpoint contract from PRD section 3.4. `CheckpointState`,
  the `CheckpointStore` protocol, a working directory-based `LocalCheckpointStore`,
  `should_checkpoint`, and `install_preemption_handler`.
- `sft_warmup.py`, `expert_iteration.py`: documented skeletons of the two stages.

## What is stubbed

- `HubCheckpointStore` raises `NotImplementedError`. It needs `huggingface_hub`, which is not
  an approved dependency yet.
- `sft_warmup.main` and `expert_iteration.main` load their configs and then raise
  `NotImplementedError`. They need a training framework, which is not chosen or approved.
- The kill-and-resume proof test from PRD section 3.4 does not exist yet.

## The checkpoint rule in brief

A run checkpoints every N steps or M minutes, whichever comes first, and on SIGTERM. A
checkpoint holds everything needed to resume and is uploaded off the machine as it is
written. A checkpoint counts only once its completion marker, written last, exists. Runs
resume from the latest complete checkpoint by default. Retention keeps the last K plus named
milestones.
