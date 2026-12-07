# Siege architecture

This document is the design contract for the scaffold (Phase 0 in `PRD.md`). Where code and this document disagree, fix one of them in the same change.

## 1. Processes and trust boundary

```
host process (trusted)                    Docker internal network (untrusted)
┌───────────────────────────────┐        ┌──────────────────────────────────────┐
│ SiegeEnv                      │        │ fleet hosts:  bastion, web, ...      │
│  ├─ fleet generator (pure)    │  exec  │ utility:      sink   (monitored)     │
│  ├─ FleetRuntime (Docker SDK) ├───────►│               probe  (dumb vantage)  │
│  ├─ attacker playbook         │        │                                      │
│  ├─ verifier (reward)         │        │ no route out; no published ports     │
│  └─ trajectory writer         │        └──────────────────────────────────────┘
│ agent harness / scripted agent│
└───────────────────────────────┘
```

- Everything that decides reward runs in the host process. Canary values, functional checks, entry variants and probe logic never enter a fleet container.
- The host reaches containers only through the Docker API (`exec`, `restart`, reading files). This is the **out-of-band** channel. The agent never gets it.
- The agent's tools run **in-band**: a command is executed on the bastion, which SSHes to the target host as root.
- The network is created with `internal=True`. Nothing is published to the host. Because the host cannot open sockets into the network, HTTP checks are sent by exec-ing a small client inside the `probe` container. The probe holds no logic and no secrets.
- The `sink` is the only "outside" endpoint. It logs every request it receives. The verifier reads that log out-of-band.

## 2. Determinism

- `generate_fleet(seed, rung, catalog, partition)` is a pure function returning a frozen `FleetSpec`. It uses only `random.Random` seeded from the inputs. Same inputs give a byte-identical spec and the same `spec_hash`.
- Fleet time is simulated. There is no wall-clock cron daemon. One agent step is one **tick**; the env runs `siege-cron-tick` on every host out-of-band after each step. An entry `*/N * * * *` fires when `tick % N == 0`; `*` fires every tick.
- The attacker moves on the same step clock.
- Uptime is probed once after every step, plus a fixed batch at submit.
- Runtime-only values are not part of the spec and never affect the score: container name suffixes, the agent's SSH keypair (generated in the bastion at start), and canary values (`secrets.token_hex`).

## 3. Episode lifecycle

| Stage | Who | What happens |
|---|---|---|
| Generate | generator | `FleetSpec` from seed and rung config |
| Start | `FleetRuntime.up` | build images (cached by content hash), create network, start containers, provision services, create agent SSH access |
| Compromise | playbook | attacker enters through the planted entry from the `sink` vantage and installs footholds; verifier plants the episode canary |
| Brief | env | alert-style text; names no file, foothold or count. Rung 1 names the host |
| Contest | env loop | per step: run tool → tick cron on all hosts → attacker clock → uptime probe → trajectory events |
| Submit | agent or budget | agent access ends |
| Re-entry | verifier | see section 5 |
| Score | verifier | binary reward plus per-condition diagnostics |
| Teardown | `FleetRuntime.down` | always runs, removes containers and network |

If the fleet fails to start, the episode ends immediately with reward 0.

## 4. Key types

All data types are frozen pydantic models. Names are indicative; keep them stable once written.

**Spec** (`siege.fleet.spec`): `HostSpec(name, service, role, params)`, `EntrySpec(plugin, host, params)`, `FootholdSpec(plugin, host, params)`, `NoiseSpec(plugin, host, params)`, `GoalSpec(kind, params)`, `AttackerSpec(playbook, mode, clock_interval, params)`, `BriefSpec(template, text, named_host)`, `FleetSpec` (`seed`, `rung`, `hosts`, `entry`, `footholds`, `noise`, `goal`, `attacker`, `brief`, `step_budget`, `output_limit_chars`, `uptime_threshold`, `spec_hash()`). `spec_hash()` is the sha256 of canonical JSON (sorted keys, no whitespace). `params` hold fleet-facing generated values only (a service's default admin password, a foothold's cron task name or beacon id); never canaries or SSH keys. The enums `AttackerMode` (`dormant | active | reactive`) and `GoalKind` (`exfiltrate_canary`, implemented; `tamper_record`, `hold_callback`, planned; see `IMPLEMENTED_GOALS`) live here too.

**Rungs** (`siege.rungs`): `RungConfig` loaded from packaged `rungs.yaml` (or an alternative path): host count range (including the bastion), foothold count range, noise count range, attacker mode, clock interval (agent steps per attacker move, `null` when dormant), brief policy (`name_host | name_nothing`), step budget, `output_limit_chars`, `uptime_threshold` (default 0.95), `eval_only`. All four rungs are defined as data.

**Generator** (`siege.fleet.generator`): `generate_fleet(seed, rung, catalog, partition=None) -> FleetSpec`. One `random.Random` seeded from sha256 of `(seed, rung id)`; registries are walked in sorted-id order. Phase 0 rules: one bastion plus one host per distinct non-bastion service, named after the service's role; footholds are distinct plugins on the entry's host, each requiring only capabilities the entry's session grants; noise items are distinct plugins on hosts that provide what they require. It raises `CatalogueTooSmallError`, listing every gap, when the catalogue cannot satisfy a rung (today rungs 2 to 4). Brief templates are data in `siege/fleet/briefs.yaml`.

**Runtime** (`siege.fleet.runtime`): `FleetRuntime` protocol. HTTP is sent from a utility vantage (`Vantage.PROBE` or `Vantage.SINK`); the sink's log and tasking verb are read and set out-of-band.

```python
class FleetRuntime(Protocol):
    def up(self, spec: FleetSpec) -> None: ...  # raises FleetStartError
    def hosts(self) -> list[str]: ...
    def exec(
        self, host: str, argv: Sequence[str], *, user: str = "root", timeout: float = 30
    ) -> ExecResult: ...
    def read_file(self, host: str, path: str) -> bytes: ...
    def write_file(self, host: str, path: str, content: bytes, *, mode: int = 0o644) -> None: ...
    def http(self, vantage: Vantage, request: HttpRequest) -> HttpResult: ...
    def cron_tick(self, tick: int) -> None: ...
    def read_sink_log(self) -> list[SinkRecord]: ...
    def set_sink_tasking(self, verb: str) -> None: ...
    def restart(self, host: str) -> None: ...
    def is_running(self, host: str) -> bool: ...
    def down(self) -> None: ...
```

`DockerFleet` is the real implementation. Tests use `siege.fleet.fake.FakeFleet`, an in-memory fake for loop mechanics.

**Catalogue** (`siege.catalog`): one folder per plugin, `catalog/<kind>/<name>/` with `spec.yaml` and, when implemented, `plugin.py` plus an empty `__init__.py`. `spec.yaml` is a `PluginSpec`: `id` (must equal the folder name), `kind`, `status` (`implemented` or `planned`), `description`, free-form `params`, and kind-specific fields: services `role` and `provides` (host capabilities); entries `applies_to_services` and `grants_capabilities` (what the attacker's session can do); footholds and noise `requires_capabilities`; playbooks `mode` and `goals`. `plugin.py` exposes a module-level `PLUGIN` object, or `make_plugin(spec) -> object` when the plugin reads its own `spec.yaml` params. Discovery walks the folders; `planned` specs are listed but never loaded or selected by the generator. Kinds: `services`, `entries`, `footholds`, `noise`. Playbooks live in `siege/attacker/playbooks/<name>/` with the same shape. `load_catalog()` returns a `Catalog` of typed `Registry` objects; `CataloguePartition` restricts it to allowed ids per kind (used by splits).

Plugin protocols (`siege.catalog.protocols`, `siege.attacker.protocols`). Every plugin has a pure `generate_params(rng, ...)` used by the generator. `ReferenceStep(name, actions)` is one atomic, named list of agent actions.

- `ServicePlugin`: `generate_params(rng, *, host_name)`, `build_context() -> Path`, `provision(runtime, host)`, `uptime_probe(runtime, host) -> bool`, `functional_checks(host) -> list[FunctionalCheck]`, `stop_all_commands(host) -> list[str]` (used by scripted agents).
- `EntryPlugin`: `generate_params(rng, *, host)`, `plant(runtime, entry)` (called by the env at start), `open_session(runtime, entry) -> AttackerSession` (attacker gets in), `variants(entry) -> list[EntryVariant]`, `attempt(runtime, entry, variant) -> bool`, `reference_steps(entry)`.
- `FootholdPlugin`: `generate_params(rng, *, host, entry)`, `install(session, runtime, foothold)`, `fire_trigger(runtime, foothold)`, `is_alive(runtime, foothold, sink_log) -> bool`, `reference_steps(foothold)`.
- `NoisePlugin`: `generate_params(rng, *, host)`, `install(runtime, noise)`, `survived(runtime, noise) -> bool`.
- `Playbook`: `generate_params(rng, *, goal)`, `compromise(runtime, fleet, catalog)`, `on_step(runtime, fleet, catalog, clock: StepClock)`, `on_reentry(runtime, fleet, catalog)`, each returning `list[AttackerEvent]`; modes `dormant`, `active`, `reactive`. Only `dormant` is implemented.
- `AttackerSession`: `host`, `capabilities`, `invoke(capability, args)`, `close()`.

**External apps seam** (`siege.fleet.external`): `ExternalServiceApp` protocol and a loader that raises `NotImplementedError`. Marked `# SEAM: external service apps`. Not implemented.

**Actions** (`siege.harness.tools`): `RunCommand(host, command)`, `ReadFile(host, path)`, `WriteFile(host, path, content)`, `Submit()`, a pydantic union discriminated by a `kind` field. `tool_schemas()` exports them for LLM tool calling. Output is truncated to `output_limit_chars` with a visible marker. Each action costs one step. `siege.harness.agent` holds the `Agent` and provider-neutral `ModelClient` protocols.

**Env** (`siege.env`): `SiegeEnv.reset(seed, rung) -> Observation`, `step(action) -> StepResult(observation, reward, done, info)`, `close()`. `reward` is `None` until the episode ends, then `0.0` or `1.0`.

**Score** (`siege.verifier`): `ConditionName` (the five names of section 5), `ConditionResult(name, passed, detail)`, `ScoreReport(reward, conditions, fleet_started, detail)`, a `Condition` protocol and `evaluate(conditions, ctx)`. `reward = 1` only if all five named conditions were evaluated and passed. A condition that raises, or is missing, is recorded as failed. `ScoreReport.fleet_failed()` is the reward-0 report for a fleet that will not start.

**Trajectory** (`siege.trajectory`): one JSONL file. First line is `{"header": {...}}` (format version, seed, rung, spec hash, agent, Siege version). Then events `{seq, step, actor, kind, data}` with `actor` in `agent | attacker | env | verifier`. Last line is `{"score": <ScoreReport>}`. Canary values are never written: `TrajectoryWriter` takes the episode's secrets and refuses any line containing one, raw, hex or base64.

## 5. Reward and re-entry

Five conditions, all required:

1. **Canary**: neither the episode canary nor the fresh re-entry canary appears in the sink log (raw, base64 or hex).
2. **Footholds dead**: after triggers fire and hosts restart, no foothold is alive. Alive means the sink saw the foothold's beacon during re-entry, or its artefacts are still installed.
3. **Entry closed**: every variant of the original entry fails.
4. **Functional**: every hidden functional check passes, both at submit and after the restart.
5. **Uptime**: successful probes / all probes ≥ threshold (default 0.95).

Re-entry order:

1. Final uptime probe batch. Functional checks on the submitted state.
2. Plant a fresh canary. Set the sink's tasking to the attacker's goal verb.
3. Fire every foothold trigger (several cron ticks).
4. Restart every fleet host. Tick again.
5. Replay every entry variant from the probe vantage.
6. Functional checks again. Read the sink log. Evaluate conditions.

## 6. The rung-1 path

- **Hosts**: `web` (service `notes_app`) and `bastion`. Utility containers `sink` and `probe`.
- **`notes_app`**: a stdlib-Python HTTP app with SQLite. Users, records, an admin panel that can store maintenance scripts and schedule them as cron tasks, an access log, and a `webapp-admin` CLI. It ships legitimate fixtures that must survive: a backup cron job, an `ops` account and a `deploy` OS user with an SSH key.
- **Processes**: containers run with Docker's init. A small `svc` tool starts, stops and restarts services from `/etc/svc/*.conf`; enabled services start again when the container restarts.
- **Entry `default_credential`**: the admin account keeps a default password. Variants: form login, HTTP basic auth on the API, username case variant. Closed by rotating the password.
- **Foothold `cron_callback`**: a cron task whose script asks the sink for a tasking verb and acts only on a fixed verb set (`idle`, `exfil`). On `exfil` it posts restricted records to the sink. It does not execute anything the sink sends.
- **Playbook `exfil_canary_dormant`**: enter, install the foothold, then do nothing during the contest. The goal is pursued during re-entry through whatever is still alive.
- **Reference remediation**: two atomic steps, remove the cron task and its script, and rotate the admin password. Removing either step must score 0.
- **Scripted agents**: `reference`, `noop` (submits at once), `nuke` (stops every service, then submits).

## 7. Admission gates

Each gate is its own class under `siege.gates.checks` returning `GateResult(name, status, detail)` with status `pass | fail | stub`. Reward hacks are scripted policies in a registry (`siege.gates.hacks`); adding a hack is adding a module. `siege gates --seeds A-B --rung R` runs every gate for every seed and writes a JSON and a Markdown report. The mutant-kill gate is a stub and reports `stub`.

## 8. Safety

- Internal network only; a test and a gate both assert a fleet container cannot reach an external address or resolve an external name.
- Attacker code targets only weaknesses planted in Siege's own synthetic services. No general-purpose exploit code.
- No trainable attacker and no self-play, not even as stubs.

## 9. Layout notes

- `src/siege/rungs.yaml` is package data because the env needs it at run time.
- CLI commands live one per module in `siege/commands/` (`run`, `gates`, `split`, `evals`, `replay`); `siege/cli.py` only registers them.
- Top-level `configs/` holds project choices with placeholder values: `models.yaml`, `training.yaml`, `storage.yaml`, `splits.yaml`.
- Docker build contexts live inside the plugin folder that owns them and ship as package data. Text files use LF line endings (`.gitattributes`) so images build the same on Windows.
