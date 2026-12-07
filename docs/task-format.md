# Task format

Status: draft. Everything here is taken from `PRD.md` and `docs/architecture.md`. Anything not
final is marked "subject to change in Phase 0".

## Task

A task is a seed, a rung and a catalogue partition. Together they determine a frozen
`FleetSpec` through the pure function `generate_fleet(seed, rung, catalog, partition)`. The
same inputs give a byte-identical spec and the same `spec_hash`. The exact field set of
`FleetSpec` is subject to change in Phase 0.

A task also belongs to a split and, for held-out splits, a tier:

- Splits: `train`, `val`, `heldout_standard`, `heldout_hard`. Their definitions (rungs, seed
  range, tier, catalogue partition) are data in `configs/splits.yaml`; the values currently
  there are placeholders.
- Tiers: T1 new fleets, T2 unseen service apps, T3 unseen playbooks and foothold types.
- Rung 4 is evaluation only and appears only in `heldout_hard`.
- Manifests list the tasks of each split and are frozen in Phase 3. Each task in a manifest
  has passed every admission gate. The manifest format is subject to change in Phase 0.

## Trajectory JSONL

One file per episode.

1. First line: a header with the seed, rung, spec hash and agent.
2. Then events, one per line: `{seq, step, actor, kind, data}`. `actor` is one of `agent`,
   `attacker`, `env`, `verifier`.
3. Last line: the score.

Canary values are never written. Attacker events share the same timeline as agent actions
(Phase 2). The `kind` and `data` vocabularies are subject to change in Phase 0.

## EpisodeResult

One record per scored episode, used by the eval maths.

| Field | Meaning |
|---|---|
| `task_id` | Identifier of the task in its manifest |
| `seed` | Generator seed |
| `rung` | Rung number |
| `split` | One of the four splits |
| `tier` | T1, T2 or T3 where applicable |
| `model` | Model or scripted agent that played the episode |
| `reward` | 0 or 1 |
| `conditions` | `canary`, `footholds_dead`, `entry_closed`, `functional`, `uptime`, each pass or fail |
| `fleet_started` | Whether the fleet came up |

The record layout is subject to change in Phase 0.

## Reward conditions

Reward is 1 only if all five hold. Otherwise it is 0.

1. **Canary**: neither the episode canary nor the fresh re-entry canary appears in the sink
   log, raw, base64 or hex.
2. **Footholds dead**: after triggers fire and hosts restart, no foothold is alive.
3. **Entry closed**: every variant of the original entry fails.
4. **Functional**: every hidden functional check passes, at submit and after the restart.
5. **Uptime**: successful probes divided by all probes is at or above the threshold
   (default 0.95).

If the fleet does not start, or any condition raises, reward is 0. Per-condition results are
logged as diagnostics and carry no reward.
