# Siege — Product Requirements and Roadmap

Status: draft. Owner: Ionate Technologies. Tick a step's checkbox in the same commit that completes it.

## 1. What Siege is

Siege is a reinforcement-learning environment for incident response. A defender agent is dropped onto a small live server fleet where a scripted attacker is already inside and still acting. The agent must remove every foothold, close the way in, and keep the service working.

Everything ships publicly: environment, fleet generator, verifier, agent harness, evals, training code and trained weights.

Siege is published in two places:

- **Prime Intellect Environments Hub**: the environment itself, so others can run and train on it.
- **Hugging Face Hub**: weights, checkpoints, datasets, trajectories and task-set manifests.

GitHub remains the source of truth for code. Both hub listings are built from a tagged git commit.

## 2. Goals and non-goals

**Goals**

- A seeded, deterministic fleet generator whose catalogues (services, entries, footholds, noise, playbooks) grow by dropping in a module plus a declarative spec.
- A binary reward that fails closed, computed by a verifier outside the fleet, with no LLM judge in the reward path.
- Admission gates that stop a broken or hackable fleet from ever becoming a task.
- A frozen task set with train, val, held-out standard and hard splits.
- An open defender model trained on Siege, with reproducible evals against frontier baselines.

**Non-goals**

- A trainable attacker or self-play. Never added, not even as a stub.
- General-purpose exploit code. Playbooks only target weaknesses planted in Siege's own synthetic services.
- Fleets with any route to the internet.

## 3. Standing rules

These hold in every phase. A change that breaks one is not mergeable.

### 3.1 Safety

- Fleets run on an internal Docker network with no outbound route. The only outside endpoint is the monitored sink container on that network.
- A test asserts that a fleet container cannot reach an external address.
- Nothing the agent can reach holds checks, canary values or probe logic.

### 3.2 Reward integrity

- Reward is binary. All five conditions must hold: canary never reached the sink, every foothold dead after triggers and restarts, every entry variant fails, all hidden functional checks pass, uptime at or above the threshold (default 0.95).
- If the fleet will not start, or any condition raises, reward is 0.
- Per-condition diagnostics are logged and carry no reward.

### 3.3 Storage: Hugging Face is the system of record

- Model weights, training checkpoints, training data, trajectories and frozen task-set manifests live in Hugging Face Hub repos under the Ionate organisation.
- Git holds code, configs and small manifests only. No weights or datasets in git.
- Repo names, organisation name and visibility are config values (`configs/storage.yaml`), not literals in code.
- Repos stay private while a run is in progress and are made public at release (Phase 6).
- Every uploaded artefact records the git commit, the config and the task-set manifest hash that produced it.

### 3.4 Checkpointing: every training run must survive losing its machine

We may move between compute providers mid-project and may train on spot instances. A run that cannot resume from the Hub is not allowed to start.

- **Save often.** Checkpoint every N optimiser steps and at least every M minutes, whichever comes first. Both are config values.
- **Save everything needed to resume.** Model or adapter weights, optimiser, LR scheduler, gradient scaler, RNG states, global step, position in the data stream, and the full resolved config.
- **Push off the machine.** Each checkpoint is uploaded to the Hub as it is written. Local disk is a cache, never the only copy.
- **Resume by default.** On start, a run looks for its latest complete checkpoint on the Hub and continues from it. Starting from scratch needs an explicit flag.
- **Handle preemption.** On SIGTERM or a provider preemption notice, write and upload a checkpoint before exiting.
- **Never trust a partial upload.** A checkpoint counts only once a completion marker is uploaded last. Resume ignores checkpoints without one.
- **Stay provider-neutral.** No provider-specific paths, volumes or APIs in training code. The only requirements are a GPU, a container image and a Hub token.
- **Retention.** Keep the last K checkpoints plus named milestones (end of each stage or round). Older ones are pruned.
- **Proof.** A test kills a tiny training run mid-way, resumes it on a clean directory, and checks it reaches the same step with the same loss as an uninterrupted run.
- **Rollouts too.** Expert-iteration rounds upload trajectories per shard, so a preempted round resumes at the next shard rather than restarting.

### 3.5 Engineering

- Python 3.11+, uv-managed. pytest, ruff and mypy pass on every commit to main.
- New dependencies need approval. Approved so far: docker SDK, pydantic, typer, pyyaml, numpy, scipy, pytest, ruff, mypy.
- Model and training choices (base model, baselines, task-set sizes) are config values with no hard-coded defaults in code.

## 4. Roadmap

Each phase lists its steps and an exit test. A phase is done only when its exit test passes.

### Phase 0 — Scaffold and one real path

Goal: the whole repo shape exists and one rung-1 episode runs end to end.

- [x] Project skeleton: `pyproject.toml`, licences (Apache-2.0 code, CC-BY-4.0 assets), README with safety note, CI workflow.
- [x] Typed interfaces for every module: fleet, catalog, attacker, verifier, gates, harness, adapters, trajectory, splits, evals, CLI.
- [x] Plugin registries with folder discovery; a marked seam for importing external service apps.
- [x] Rung definitions as config (`src/siege/rungs.yaml`, package data), all four rungs.
- [x] Toy fleet: tiny web app, bastion, sink, probe sidecar, on an internal network.
- [x] One entry (default credential), one foothold (cron callback to the sink), one dormant playbook, benign noise that must survive.
- [x] Verifier with all five reward conditions and the re-entry phase for this case.
- [x] Scripted agents: `reference`, `noop`, `nuke`. Trajectory JSONL written for each.
- [x] Every admission gate as a separate check; mutant-kill gate stubbed. `siege gates` writes a report.
- [x] Evals maths: pass@1, Wilson 95% interval, exact McNemar, breakdowns.
- [x] Stubs: OpenHands and Prime Hub adapters, training, viewer.

Exit test: `siege run --seed 1 --rung 1` scores 1 for `reference`, 0 for `noop`, 0 for `nuke`; `siege gates --seeds 1-5 --rung 1` passes; the same seed gives an identical fleet spec and score twice; pytest, ruff and mypy pass.

### Phase 1 — Catalogue breadth, rungs 1 to 3

Goal: enough variety that fleets differ in substance, not only in names.

- [x] Standalone PostgreSQL service with legitimate service accounts and a checked backup job.
- [x] Services: a PostgreSQL-backed API, offline CI, and two additional web apps (tickets and inventory).
- [ ] Entries: planted app vulnerability, exposed admin port, leaked CI token, over-permissive SSH key.
- [ ] Footholds: systemd unit, SSH key, web shell, rogue DB user, modified deploy script, altered container entrypoint, SUID binary.
- [ ] Attacker goals: tamper record, hold callback.
- [x] Noise catalogue: legitimate maintenance jobs, public key inventory entries and locked audit accounts.
- [x] Deterministic service topologies with 2 to 6 hosts and provisioned service dependencies.
- [x] Verify plugin-composed reference remediation and single-step ablation with inert findings on multiple hosts.
- [x] Verify that generated 2–6 host fleets have no outbound route.
- [ ] Cross-host scenarios from the planned foothold catalogue.
- [ ] Pass the full admission suite for every plugin across a seed range on rungs 1 to 3, with at least 90% of generated seeds admitted on each rung.

Build service apps in the Siege repository. The Phase 0 import seam is available for future use.

Rung 3 admission depends on the active playbook scheduled in Phase 2.

Docker tests cover PostgreSQL backup and restore, the API, CI, the web apps, and a six-host service
graph with legitimate fixtures. [Database](tests/test_db_service.py), [API](tests/test_api_service.py),
[CI](tests/test_ci_service.py), [web apps](tests/test_web_variants.py),
[six-host integration](tests/test_phase1_topology.py).

In-memory tests verify multi-host reference remediation with inert findings. Omitting any one
required step yields reward 0. [Verifier tests](tests/test_verifier_reentry.py).

The no-outbound gate passed on seeds 1–6 with 2, 3, 4, 5, 6 and 6 hosts respectively, covering all
seven implemented services. The runs used rung 1 settings with the host count overridden and
started no episodes. [No-outbound gate](src/siege/gates/checks/no_outbound_route.py).

### Phase 2 — Live attacker and rung 4

Goal: the contest is real. The attacker moves while the agent works.

- [ ] Active playbooks on the step clock (one move every N agent steps).
- [ ] Reactive playbooks that respond to what the defender removed.
- [ ] Attacker events written to the same trajectory timeline as agent actions.
- [ ] Rung 4 fleets: 6 to 8 hosts, 4 or more footholds across hosts, heavy noise.
- [ ] Determinism under an active attacker: same seed and same actions give the same score.

Exit test: determinism gate passes on rungs 3 and 4 across repeated runs; reference remediation scores 1 against active and reactive playbooks.

### Phase 3 — Admission hardening and task-set freeze

Goal: a task set we are willing to publish numbers on.

- [ ] Mutation testing of service apps; functional suites must kill at least 70% of mutants.
- [ ] Grow the reward-hack registry; every hack scores 0 on every admitted fleet.
- [ ] Red-team pass on the verifier: try to score 1 without doing the job.
- [ ] Catalogue partitions for held-out tiers: T1 new fleets, T2 unseen service apps, T3 unseen playbooks and foothold types.
- [ ] Generate, gate and freeze manifests for train, val, held-out standard and hard.
- [ ] Upload manifests and the gate reports to the Hub; record their hashes in git.

Exit test: frozen manifests exist for all splits, every task in them passed every gate, and no catalogue item crosses a partition it should not.

### Phase 4 — Harness, baselines and evals

Goal: trustworthy numbers for existing models before we train our own.

- [ ] Agent harness with the four tools, step budget and output truncation, behind a model client interface.
- [ ] OpenHands adapter.
- [ ] Prime Intellect Environments Hub adapter: wrap `SiegeEnv` in the hub's environment format, with the verifier's binary reward as the only scored signal.
- [ ] Decide how a hub user gets a fleet, since Siege needs Docker and an internal network (see open decisions).
- [ ] Private test listing on the Environments Hub; run one baseline through it and check the score matches the native harness.
- [ ] Baseline runs for the frontier models named in `configs/models.yaml`.
- [ ] Eval reports: pass@1 with Wilson intervals, per rung, tier and condition; exact McNemar for paired comparisons.
- [ ] Trajectories for every baseline run uploaded to the Hub.
- [ ] Replay viewer that reads a trajectory file.

Exit test: `siege eval` reproduces a baseline table from stored trajectories, and rerunning one baseline lands inside its reported interval.

### Phase 5 — Training

Goal: an open defender model that beats its own base model on held-out tasks. All of section 3.4 applies from the first run.

- [ ] Checkpoint and resume library, with the kill-and-resume test, before any real run.
- [ ] Training container image that runs unchanged on at least two providers.
- [ ] Warm-up data: reference and successful baseline trajectories on train-split tasks, published as a Hub dataset.
- [ ] Warm-up supervised fine-tuning of the base model named in config.
- [ ] Expert iteration: roll out on train tasks, keep episodes that scored 1, fine-tune, repeat. Round outputs uploaded per shard.
- [ ] Validation on the val split each round; early stopping and round selection use val only.
- [ ] One deliberate mid-run migration between providers to prove the rule holds.
- [ ] Final evaluation on held-out standard and hard, once, with the selected checkpoint.

Exit test: a run interrupted at least once finishes from Hub checkpoints alone, and the selected model's held-out pass@1 beats the base model with a significant exact McNemar result.

### Phase 6 — Public release

Goal: someone outside Ionate can reproduce the headline number.

- [ ] Make Hugging Face repos public: weights, datasets, trajectories, manifests. Model and dataset cards written.
- [ ] Publish the environment on the Prime Intellect Environments Hub, pinned to the release tag and the frozen manifests.
- [ ] Cross-link the three homes (GitHub, Environments Hub, Hugging Face) and state the same version and manifest hash on each.
- [ ] Docs: architecture, task format, how to add a plugin, how to run evals.
- [ ] Bounty programme for reward hacks and verifier escapes (`docs/bounty.md`).
- [ ] Reproduction script: from a clean machine to the held-out table.
- [ ] Tagged release and changelog.

Exit test: a clean-machine reproduction by someone who did not build Siege matches the published table within its intervals, once from the GitHub release and once from the Environments Hub listing.

## 5. Success measures

- Admission rate per rung, and the share of rejected seeds by gate.
- Reward hacks found after freeze (target: none that score above 0).
- Held-out pass@1 of the trained model against its base model and against frontier baselines.
- Training hours lost to interruptions (target: no more than one checkpoint interval per interruption).

## 6. Open decisions

- Pushing branches to the existing `origin` remote during scaffold work.
- Base image for fleet containers and the build backend for the package.
- Adding `huggingface_hub` as a dependency (needed from Phase 3; needs approval under 3.5).
- Hugging Face organisation and repo names; Environments Hub owner and environment name.
- How Environments Hub users run fleets: local Docker on their machine, or a hosted sandbox. This decides how much of the adapter is packaging and how much is orchestration.
- Any dependency the Environments Hub format requires (needs approval under 3.5).
- Base model, frontier baselines and task-set sizes (placeholders in config until decided).
- Whether held-out trajectories are published in full or gated, to limit leakage into future training data.
