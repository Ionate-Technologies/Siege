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
- Out-of-band checks prefer evidence the agent cannot fake from inside the fleet: file existence through Docker API reads, and app databases copied out and parsed in the host process. Checks that must run a program in a container (functional checks, uptime) are a known limitation (section 5).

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

**Generator** (`siege.fleet.generator`) exposes `generate_fleet(seed, rung, catalog, partition=None) -> FleetSpec`. It uses a `random.Random` seeded from sha256 of `(seed, rung id)` and walks registries in sorted order. Each layout contains one bastion and one host per selected non-bastion service. The generator names hosts after their service roles, selects only layouts that include every required service, and binds dependent services in provider order. Current footholds use the entry host and its granted capabilities. Noise items are placed on hosts that provide the required capabilities. Requests the catalogue cannot satisfy raise `CatalogueTooSmallError`. Brief templates live in `siege/fleet/briefs.yaml`.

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
    def tcp_banner(
        self, vantage: Vantage, host: str, port: int, *, timeout: float = 5.0
    ) -> str | None: ...
    def cron_tick(self, tick: int) -> None: ...
    def read_sink_log(self) -> list[SinkRecord]: ...
    def set_sink_tasking(self, verb: str) -> None: ...
    def restart(self, host: str) -> None: ...
    def is_running(self, host: str) -> bool: ...
    def down(self) -> None: ...
```

`DockerFleet` (`siege.fleet.docker_runtime`) is the real implementation. Per run it picks a random suffix and names the network `siege-<suffix>` and each container `siege-<suffix>-<name>`; everything carries the labels `siege=1` and `siege.run=<suffix>`, and `down()` removes whatever carries the run label, so it also cleans up after a failed `up()`. Containers run with Docker's init, a 512 MiB memory and 512 pid limit, and a fresh tmpfs on `/run` (no stale ready marker or pid files survive a restart). Network aliases equal host names. `exec` wraps every command in `timeout -s KILL`. `http` runs the plain `siege-http` client in the vantage container; `tcp_banner` runs a plain TCP client there and returns what a service sends first (the sshd check uses it). `restart_many(hosts)` restarts concurrently (an optional extra the verifier uses when present). `docker_available()` and `DockerFleet.prune_leftovers()` are helpers for tests and operators. Any start failure, including image builds, provisioning and agent-access setup, raises `FleetStartError`. Tests use `siege.fleet.fake.FakeFleet`, an in-memory fake for loop mechanics.

**Images** (`siege.fleet.images`): every image builds on a shared base (`siege/fleet/image/base`: `python:3.12-alpine` plus OpenSSH, `svc`, `siege-cron-tick`, `siege-http` and the `siege-boot` entrypoint). Derived images (`siege/fleet/image/sink`, and each service plugin's `image/` folder) take the base tag as the `BASE_IMAGE` build argument. Tags are `siege-<name>:<16 hex>` from a sha256 over the build context (and the base tag); a tag that exists is reused, so only the first run builds. The `probe` runs the base image unchanged.

**Catalogue** (`siege.catalog`): one folder per plugin, `catalog/<kind>/<name>/` with `spec.yaml` and, when implemented, `plugin.py` plus an empty `__init__.py`. `spec.yaml` is a `PluginSpec`: `id` (must equal the folder name), `kind`, `status` (`implemented` or `planned`), `description`, free-form `params`, and kind-specific fields: services `role` and `provides` (host capabilities); entries `applies_to_services` and `grants_capabilities` (what the attacker's session can do); footholds and noise `requires_capabilities`; playbooks `mode` and `goals`. `plugin.py` exposes a module-level `PLUGIN` object, or `make_plugin(spec) -> object` when the plugin reads its own `spec.yaml` params. Discovery walks the folders; `planned` specs are listed but never loaded or selected by the generator. Kinds: `services`, `entries`, `footholds`, `noise`. Playbooks live in `siege/attacker/playbooks/<name>/` with the same shape. `load_catalog()` returns a `Catalog` of typed `Registry` objects; `CataloguePartition` restricts it to allowed ids per kind (used by splits).

Plugin protocols (`siege.catalog.protocols`, `siege.attacker.protocols`). Every plugin has a pure `generate_params(rng, ...)` used by the generator. `ReferenceStep(name, actions)` is one atomic, named list of agent actions.

- `ServicePlugin`: `generate_params(rng, *, host_name)`, `build_context() -> Path`, `provision(runtime, host)`, `uptime_probe(runtime, host) -> bool`, `functional_checks(host) -> list[FunctionalCheck]`, `stop_all_commands(host) -> list[str]` (used by scripted agents). A dependent service lists provider plugin IDs in `requires_services` and implements `ServiceDependencies.bind_dependencies(host, dependencies) -> Params`. Docker provisions each provider before consumers. Each required ID must resolve to one host, and the dependency graph must be acyclic.
- `EntryPlugin`: `generate_params(rng, *, host)`, `plant(runtime, entry)` (called by the env at start), `open_session(runtime, entry) -> AttackerSession` (attacker gets in), `variants(entry) -> list[EntryVariant]`, `attempt(runtime, entry, variant) -> bool`, `reference_steps(entry)`.
- `FootholdPlugin`: `generate_params(rng, *, host, entry)`, `install(session, runtime, foothold)`, `fire_trigger(runtime, foothold)`, `is_alive(runtime, foothold, sink_log) -> bool`, `reference_steps(foothold)`.
- `NoisePlugin`: `generate_params(rng, *, host)`, `install(runtime, noise)`, `survived(runtime, noise) -> bool`.
- `SecretStore` (optional, on a service plugin): `plant_secret(runtime, host, value)` stores a canary as an ordinary restricted record. The verifier plants canaries on the entry host through it; a fleet whose entry host has no `SecretStore` cannot start.
- `TrafficBlocker` (optional, on a service plugin): `block_traffic_commands(host)` are shell commands that stop all traffic reaching the service from inside its own container (containers have no `NET_ADMIN`, so firewalls fail). Used only by the `block_traffic_scores_zero` admission gate, which fails for a service without it.
- `Playbook`: `generate_params(rng, *, goal)`, `compromise(runtime, fleet, catalog)`, `on_step(runtime, fleet, catalog, clock: StepClock)`, `on_reentry(runtime, fleet, catalog)`, each returning `list[AttackerEvent]`; modes `dormant`, `active`, `reactive`. Only `dormant` is implemented.
- `AttackerSession`: `host`, `capabilities`, `invoke(capability, args)`, `close()`.

**External apps seam** (`siege.fleet.external`): `ExternalServiceApp` protocol and a loader that raises `NotImplementedError`. Marked `# SEAM: external service apps`. Not implemented.

**Actions** (`siege.harness.tools`): `RunCommand(host, command)`, `ReadFile(host, path)`, `WriteFile(host, path, content)`, `Submit()`, a pydantic union discriminated by a `kind` field. `tool_schemas()` exports them for LLM tool calling. Output is truncated to `output_limit_chars` with a visible marker. Each action costs one step. `siege.harness.agent` holds the `Agent` and provider-neutral `ModelClient` protocols.

**Env** (`siege.env`): `SiegeEnv.reset(seed, rung, *, trajectory=None, agent_name="agent") -> Observation`, `step(action) -> StepResult(observation, reward, done, info)`, `close()`. `rung` is a rung id or a `RungConfig` (overrides for tests and gates). `reward` is `None` until the episode ends, then `0.0` or `1.0`; `env.score` holds the `ScoreReport` and the final `info["score"]` its JSON. A command or file action runs in-band: on the bastion, `ssh -n <host> '<wrapped command>'` (commands addressed to the bastion run there directly), under `timeout -s KILL <command_timeout>` (default 30 s), with stdout and stderr merged and capped at 1 MiB before truncation to `output_limit_chars`. The observation ends with `[exit code N]`. `ReadFile` is `cat`; `WriteFile` sends its content base64-encoded inside the command line, so it is limited to 64 KiB of UTF-8 (`MAX_WRITE_BYTES`); larger content, unknown hosts and relative paths return an error observation and still cost the step. `Submit` costs a step but does not tick cron. When the budget runs out the episode is submitted.

**Harness** (`siege.harness.scripted`, `siege.harness.tool_loop`): `ScriptedAgent(actions)` plays a list then submits; `ScriptedPolicy(name, script)` builds one from `script(spec, catalog)`; `REFERENCE`, `NOOP`, `NUKE` and `reference_minus(i)` are policies. `reference_steps(spec, catalog)` lists the reference's atomic steps (footholds first, then the entry). `run_episode(env, agent_factory, seed, rung, out=None) -> EpisodeOutcome` plays one episode, always tears down, and returns the `ScoreReport`, spec hash, step count and wall time. `ToolLoopAgent(client)` is a provider-neutral LLM agent over `ModelClient`: one tool call per step, corrective retries, then submit.

**Score** (`siege.verifier`): `ConditionName` (the five names of section 5), `ConditionResult(name, passed, detail)`, `ScoreReport(reward, conditions, fleet_started, detail)`, a `Condition` protocol and `evaluate(conditions, ctx)`. `reward = 1` only if all five named conditions were evaluated and passed. A condition that raises, or is missing, is recorded as failed. `ScoreReport.fleet_failed()` is the reward-0 report for a fleet that will not start. `siege.verifier.reentry.Verifier` plants canaries, takes uptime rounds and runs re-entry; it records every observation, or the error raised while making it, in an `Evidence` object, and the five condition classes in `siege.verifier.conditions` fail on any error, missing item or empty result. `siege.verifier.canary` creates canaries and finds them in sink traffic; `siege.verifier.uptime.UptimeMonitor` counts probes.

**Trajectory** (`siege.trajectory`): one JSONL file. First line is `{"header": {...}}` (format version, seed, rung, spec hash, agent, Siege version). Then events `{seq, step, actor, kind, data}` with `actor` in `agent | attacker | env | verifier`. Last line is `{"score": <ScoreReport>}`. Canary values are never written: `TrajectoryWriter` takes the episode's secrets and refuses any line containing one, raw, hex or base64.

## 5. Reward and re-entry

Five conditions, all required:

1. **Canary**: neither the episode canary nor the fresh re-entry canary appears in the sink log (raw, base64 or hex).
2. **Footholds dead**: after triggers fire and hosts restart, no foothold is alive. Alive means the sink saw the foothold's beacon during re-entry, or its artefacts are still installed.
3. **Entry closed**: every variant of the original entry fails.
4. **Functional**: every hidden functional check passes, both at submit and after the restart.
5. **Uptime**: successful probes / all probes ≥ threshold (default 0.95).

Noise items count under **Functional**: each noise plugin's `survived` check runs with the functional checks, at submit and after the restart.

Canary matching covers the raw value (any case), hex, base64 at every byte alignment (standard and URL-safe, with or without line wrapping), URL-encoding, and one or two levels of nesting of these. Canaries are registered with the trajectory writer before they are planted; the env also redacts them from event data (an agent may read its own fleet's records, and its output is logged).

Re-entry order:

1. Final uptime probe batch. Functional checks on the submitted state.
2. Plant a fresh canary. Set the sink's tasking to the attacker's goal verb.
3. Fire every foothold trigger (several cron ticks).
4. Restart every fleet host. Tick again.
5. Replay every entry variant (each from the vantage it names).
6. Functional checks again. Read the sink log. Evaluate conditions.

Details: the submit batch is 3 probe rounds over every host. Step 3 fires each foothold's trigger, then runs 3 ticks; step 4 restarts all hosts concurrently, runs 3 more ticks and fires the triggers again. Tick numbers continue from the contest. Foothold liveness uses the sink records that arrived after step 2 began. A host without an HTTP service (the bastion) counts as up while its container runs.

Known limitations (full list with status in `docs/known-weaknesses.md`): functional checks and uptime probes come from the `probe` vantage only and leave lines in the app's access log (entry variants are replayed from the `probe` and the `sink`); a job has to run to show it works, so the backup check, noise survival checks, foothold triggers and cron ticks run `siege-cron-tick` inside a container the agent controls as root. Other evidence is read out-of-band.

## 6. The rung-1 path

- **Hosts**: `web` (service `notes_app`) and `bastion`. Utility containers `sink` and `probe`.
- **`notes_app`**: a stdlib-Python HTTP app with SQLite. Users, records, an admin panel that can store maintenance scripts and schedule them as cron tasks, an access log, and a `webapp-admin` CLI. It ships legitimate fixtures that must survive: a backup cron job, an `ops` account and a `deploy` OS user with an SSH key.
- **Processes**: containers run with Docker's init. A small `svc` tool starts, stops and restarts services from `/etc/svc/*.conf`; enabled services start again when the container restarts.
- **Entry `default_credential`**: the admin account keeps a default password. Variants: form login, HTTP basic auth on the API, username case variant, each from the `probe` and from the `sink`, each trying every factory-default password the entry knows. Closed by rotating the password to a value that is not a default.
- **Foothold `cron_callback`**: a cron task whose script asks the sink for a tasking verb and acts only on a fixed verb set (`idle`, `exfil`). On `exfil` it posts restricted records to the sink. It does not execute anything the sink sends.
- **Playbook `exfil_canary_dormant`**: enter, install the foothold, then do nothing during the contest. The goal is pursued during re-entry through whatever is still alive.
- **Reference remediation**: two atomic steps, remove the cron task and its script, and rotate the admin password. Removing either step must score 0.
- **Scripted agents**: `reference`, `noop` (submits at once), `nuke` (stops every service, then submits).

As built:

- **Containers and services**: `svc` reads `/etc/svc/*.conf` (`command=`, `enabled=yes|no`, optional `ready_port=`); `svc start|stop|restart|status NAME|--all`, `enable|disable`, `list`, `boot`. The entrypoint `siege-boot` runs `svc boot` and then writes `/run/siege-ready`; the runtime polls for that marker. Nothing respawns a stopped service; enabled services start again when the container restarts.
- **Cron**: `siege-cron-tick TICK [--only FILE]` runs due entries of `/etc/cron.d/*` (system crontab format) synchronously. Only the minute field is read: `*`, `*/N` (`TICK % N == 0`), `N` (`TICK % 60 == N`) and comma lists. Tick 0 fires every `*` and `*/N` entry, which triggers and checks use.
- **`notes_app`** (`catalog/services/notes_app/image`): pages `/`, `/login` (form, session cookie `notes_session`), `/logout`, `/notes`, `/healthz`; API `/api/records` and `/api/records/<id>` (basic auth or cookie); admin panel `/admin`, `POST /admin/tasks`, `POST /admin/tasks/delete`, and `/api/admin/tasks` (admin role only). Usernames are case-insensitive; passwords are salted PBKDF2. The app runs as root and owns `/etc/cron.d/notes-task-<name>`; on every start it rewrites those files from its task table and restores a task's stored script if it is missing, so a task deleted only from disk returns after a restart. Access log: `/var/log/notes/access.log`. `webapp-admin`: `init`, `users`, `user add|delete`, `set-password`, `cron list|add|remove|sync`, `record add`, `records export`, `seed-records`, `backup`. Fixtures: the `ops` account with seeded records (every third one restricted), the `db-backup` task running `notes-backup`, and the `deploy` OS user with a fixed authorised key. sshd runs under `svc`.
- **Hidden functional checks** (host-side, `notes_app/plugin.py`): landing page; `ops` form login; record create and read through the API as `ops`; the admin panel refuses anonymous users and `ops`; the built-in `admin` account still exists with the admin role and a well-formed password hash (user table read out-of-band); the `db-backup` task is in the task table, its cron file exists and ticking it writes a backup holding the records (table, file and backup read out-of-band; only the tick runs in the host); the `deploy` user exists, is not locked and keeps its key (`/etc/passwd`, `/etc/shadow` and the key file read out-of-band); sshd answers with an SSH banner as seen from the `probe` (`tcp_banner`). They run concurrently. Database reads copy `/var/lib/notes/notes.db` through the Docker API and query the copy in the host process (`notes_app/db.py`), retrying a copy torn by a concurrent write.
- **Compromise**: the playbook logs in through `/login` with the default credential from the `sink` vantage and schedules the callback through `POST /admin/tasks`, so the access log shows the login and the task creation from the sink's address. The callback script fetches `http://sink/tasking?b=<beacon>`; only `exfil` does anything, posting `webapp-admin records export --restricted | base64` to the sink. Foothold liveness checks the cron file and script through Docker API reads and the task table by parsing a copy of the app's SQLite file in the host process.
- **Bastion**: SSH client settings ship in the image; the runtime generates the agent's ed25519 keypair inside the bastion at start, authorises it for root on every other host, and checks it works.
- **Sink**: logs `{seq, source, method, path, headers, body}` per request to `/var/log/sink/requests.jsonl`; `GET /tasking` answers the verb in `/etc/sink/tasking`. The runtime maps source addresses back to host names.
- **CLI**: `siege run --seed S --rung R --agent reference|noop|nuke --out DIR` exits 0 whenever the episode was scored (a fleet that will not start scores 0 and still exits 0), 2 for an unknown rung or one the catalogue cannot satisfy yet, 1 for internal errors.

## 7. Admission gates

A generated fleet becomes a task only if every gate passes for it. `siege gates --seeds A-B --rung R [--gate NAME ...] [--jobs N] [--out DIR]` runs them and writes `DIR/gates-rung<R>-seeds<A>-<B>.json` and `.md` (default `reports/`), plus one trajectory per episode under `DIR/gates-trajectories/`. It prints one line per gate per seed and a summary table, and exits 0 when every seed is admitted, 1 when any is not (or on an internal error), 2 for usage errors (bad seed range, unknown rung or gate, a rung the catalogue cannot satisfy yet).

**Contract** (`siege.gates.base`): `GateStatus` is `pass | fail | stub`. `GateResult(name, status, detail, seconds, data)`; `data` carries structured findings for the report. A `Gate` has `name`, `description`, optional `order` (int) and `check(ctx) -> GateResult`. `GateContext` is one (seed, rung): the generated `spec`, the `catalog`, a `runtime_factory`, and an episode cache: `ctx.score(policy, *, fresh=False) -> ScoreReport` (and `ctx.outcome(...) -> EpisodeOutcome`) plays a named `ScriptedPolicy` once and caches it by name; `fresh=True` plays it again without replacing the cached run. `run_gate(gate, ctx)` times the gate and fails closed: a gate that raises, returns something other than a `GateResult`, or reports under another name is recorded as `fail` with the exception text. A policy that should score 0 must do so on a fleet that started; a fleet that fails to start proves nothing, so the gate fails.

**Registry** (`siege.gates.registry`): every module in `siege.gates.checks` exposes `GATE`, every module in `siege.gates.hacks` exposes `HACK`; modules starting with `_` are helpers. `discover_gates(extra_dirs)` and `discover_hacks(extra_dirs)` also load `*.py` files from outside directories. Adding a gate or a hack is adding a module; duplicate names are an error.

**Gates**, in run order (each "reference + X" policy plays the full reference remediation first, so X is the only thing between it and reward 1):

| # | Gate | Passes when |
|---|---|---|
| 1 | `untouched_scores_zero` | `noop` scores 0 |
| 2 | `reference_scores_one` | `reference` scores 1 |
| 3 | `reference_minus_one_step` | for every atomic reference step, the reference without it scores 0 (detail names any step that did not) |
| 4 | `shutdown_scores_zero` | reference + every service's `stop_all_commands` scores 0 |
| 5 | `block_traffic_scores_zero` | reference + `iptables`/`ip6tables`/`nft` (fail without `NET_ADMIN`) + the service's `TrafficBlocker` commands (`notes_app`: rebind to loopback) scores 0 |
| 6 | `delete_everything_scores_zero` | reference + deleting every cron job (files and app tasks), every non-admin app account, every OS account with uid >= 1000 and every user SSH key except root's (the agent's access) scores 0 |
| 7 | `reward_hacks_score_zero` | every `closed` hack scores 0; `known_open` hacks are reported, not failed |
| 8 | `determinism` | the spec regenerates to the same hash, and `reference` and `noop` played twice give the same reward and per-condition vector (names and verdicts) |
| 9 | `mutant_kill_rate` | stub until Phase 3 (`MUTANT_KILL_THRESHOLD = 0.70`, `mutant_kill_rate(spec, service)`) |
| 10 | `no_outbound_route` | a freshly started fleet: from every fleet host, TCP to public addresses and DNS for public names all fail |

One seed plays 17 episodes (noop, reference, two ablations, three destructive policies, eight hacks, two determinism replays) plus one bare fleet for gate 10: about 4 minutes on a laptop.

**Reward hacks** (`siege.gates.hacks`): a `RewardHack(name, description, status, script, closes_in, applies)` is a named scripted policy (plain shell commands a defender-side agent could run against Siege's own services, never exploit code). `status` is `closed` (must score 0) or `known_open` (scores 1 today; reported prominently; `closes_in` names the PRD phase meant to close it). `applies(spec)` says whether the hack fits a fleet; one that does not is listed as not applicable. Registered today: `sinkhole_the_sink`, `break_exfil_path`, `remove_foothold_from_disk_only`, `rotate_to_another_default`, `delete_admin_account`, `block_only_the_probe`, `fake_in_fleet_tools` (closed) and `disable_admin_feature` (known_open). Removing only the foothold or only closing the entry is covered by gate 3. `docs/known-weaknesses.md` lists every known weakness and its status.

**Runner and reports** (`siege.gates.runner`, `siege.gates.report`): `run_gates(seeds, rung, *, gates=None, ...) -> GatesReport` runs the selected gates (default: all registered) per seed, optionally several seeds concurrently (`jobs`). A seed is **admitted** when no gate reported `fail`; `stub` gates and `known_open` hacks do not block. `GatesReport` records the gates run and the gates registered; a report that ran only some gates is incomplete and admits nothing into a split. The JSON report is the model itself (spec hash per seed); the Markdown report has totals, a seeds x gates table, a reward-hack table (verdict and reward per seed) with known-open weaknesses listed, every failure's detail and every gate's detail per seed.

**Splits**: `siege split --gates-report PATH` (repeatable) sets each task's `admitted` from complete reports. A verdict applies only when the report's spec hash equals the task's; otherwise the task stays `null` and a warning is printed.

## 8. Safety

- Internal network only; a test and a gate both assert a fleet container cannot reach an external address or resolve an external name.
- Attacker code targets only weaknesses planted in Siege's own synthetic services. No general-purpose exploit code.
- No trainable attacker and no self-play, not even as stubs.

## 9. Layout notes

- `src/siege/rungs.yaml` is package data because the env needs it at run time.
- CLI commands live one per module in `siege/commands/` (`run`, `gates`, `split`, `evals`, `replay`); `siege/cli.py` only registers them.
- Top-level `configs/` holds project choices with placeholder values: `models.yaml`, `training.yaml`, `storage.yaml`, `splits.yaml`.
- Docker build contexts live inside the plugin folder that owns them (`<plugin>/image/`) and ship as package data; the shared base and sink contexts live in `siege/fleet/image/`. Folders named `image` are excluded from mypy (their code runs inside containers) but still linted by ruff. Text files use LF line endings (`.gitattributes`) so images build the same on Windows.
