# Siege

Siege is a reinforcement-learning environment for incident response. A defender agent is dropped onto a small live server fleet where a scripted attacker is already inside and still acting. The agent must remove every foothold, close the way in, and keep the service working.

Reward is binary and fails closed. A verifier that runs outside the fleet scores each episode 1 only if all of these hold: the canary never reached the sink, every foothold is dead after triggers and restarts, every entry variant fails, all hidden functional checks pass, and uptime stays at or above the threshold. If the fleet will not start, or any check raises, the reward is 0. There is no LLM judge in the reward path.

The goal is for everything to be public: environment, fleet generator, verifier, agent harness, evals, training code and trained weights.

## Status

This is an early scaffold. The repository currently holds the project skeleton, the design documents and a minimal command-line entry point. The rung 1 path is the first thing being built; later rungs, the live attacker, training and publishing are planned. The roadmap and the state of each phase are tracked in [PRD.md](PRD.md), and the design contract is in [docs/architecture.md](docs/architecture.md).

## Quickstart

Siege needs Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and a running Docker daemon.

```
uv sync
uv run siege run --seed 1 --rung 1 --agent reference
uv run siege gates --seeds 1-5 --rung 1
```

`siege run` plays one rung-1 episode with a scripted agent (`reference`, `noop` or `nuke`), prints the reward with per-condition diagnostics and writes the trajectory under `runs/`. The first run builds the fleet images, which takes a minute; later episodes take roughly 10 to 20 seconds. `siege gates` is not implemented yet. Docker-backed tests run with `uv run pytest -m docker` and are skipped when no daemon is reachable.

## Safety

- Fleets run on an internal Docker network with no route out. The only outside endpoint is a monitored sink container on that network.
- Attacker playbooks target only weaknesses planted in Siege's own synthetic services. The repository contains no general-purpose exploit code.
- There is no trainable attacker and no self-play.
- Nothing the agent can reach holds checks, canary values or probe logic.

## Where things are published

- GitHub: source code. This repository is the source of truth.
- Prime Intellect Environments Hub: the environment itself. Planned.
- Hugging Face Hub: model weights, checkpoints, datasets, trajectories and task-set manifests. Planned.

## Licence

Source code is licensed under the Apache License 2.0 (see [LICENSE](LICENSE)). Non-code assets such as documentation, datasets, model weights and trajectories are licensed under CC BY 4.0 (see [LICENSE-ASSETS](LICENSE-ASSETS)). Copyright 2026 Ionate Technologies; see [NOTICE](NOTICE).
