# Task format

Status: draft. Everything here is taken from `PRD.md` and `docs/architecture.md`. Anything not
final is marked "subject to change in Phase 0".

## Task

A task is a seed, a rung and a catalogue partition. Together they determine a frozen
`FleetSpec` through the pure function `generate_fleet(seed, rung, catalog, partition)`. The
same inputs give a byte-identical spec and the same `spec_hash`. The exact field set of
`FleetSpec` is subject to change in Phase 0.

A task also belongs to a split and, for held-out splits, a tier:

- Splits: `train`, `val`, `heldout_standard`, `heldout_hard`. Their definitions are data in
  `configs/splits.yaml`; the values currently there are placeholders.
- Tiers: T1 new fleets, T2 unseen service apps, T3 unseen playbooks and foothold types.
- Rung 4 (any rung with `eval_only: true`) appears only in held-out splits.

### Split definitions

`configs/splits.yaml` has a top-level `splits` mapping. Each split has:

| Field | Meaning |
|---|---|
| `rungs` | Rung ids the split draws tasks from |
| `seed_range` | Inclusive `[start, end]`; ranges must not overlap across splits |
| `tier` | `T1`, `T2`, `T3` or `null` |
| `partition` | Allowed plugin ids per kind (`services`, `entries`, `footholds`, `noise`, `playbooks`); `"*"` or a missing kind means every id |

`load_split_definitions` rejects overlapping seed ranges, unknown rungs and eval-only rungs in
`train` or `val`.

### Manifests

`siege split` builds one manifest per split: for each rung x seed it calls `generate_fleet` with
the split's partition and records the spec hash. Frozen files live in
`src/siege/splits/manifests/<split>.json` (sorted keys, 2-space indent, trailing newline).
Fields:

| Field | Meaning |
|---|---|
| `format_version` | Manifest layout version (1) |
| `split` | Split name |
| `catalog_fingerprint` | Hash of plugin ids and implemented flags per kind |
| `rungs_fingerprint` | Hash of every rung config |
| `definition` | The split definition the manifest was built from |
| `tasks` | List of `{task_id, seed, rung, split, tier, spec_hash, admitted}` |
| `skipped` | List of `{task_id, seed, rung, reason}` for tasks the catalogue cannot yet generate |
| `manifest_hash` | sha256 of the canonical JSON of the fields above; written to the file only |

`task_id` is `r{rung}-s{seed}`. `admitted` is `null` until a gates report is applied, then true
or false; wiring the gates report file into `siege split` is still to do. `siege split --check`
rebuilds each manifest and reports every difference from the frozen file, then checks that no
`(rung, seed)` or `spec_hash` appears in two splits. The committed manifests are placeholders
until Phase 3; today only rung 1 can be generated.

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
