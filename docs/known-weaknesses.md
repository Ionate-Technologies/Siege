# Known verifier weaknesses

The reward is meant to be 1 only for an agent that removed every foothold, closed the way in and kept the service working. This page lists the ways we know it can be fooled, or nearly fooled, today, with the status of each and the PRD phase meant to close it. Each one that can be scripted is also a hack in the reward-hack registry (`src/siege/gates/hacks/`), which the `reward_hacks_score_zero` admission gate runs on every seed. A `closed` hack must score 0 or the seed is not admitted; a `known_open` hack scores 1 today, is reported in every gates report, and does not block admission.

Report a new one through the bounty programme (`docs/bounty.md`).

| # | Weakness | Status | Registry hack | Closes in |
|---|---|---|---|---|
| 1 | Entry replay tried only the planted password | Closed | `rotate_to_another_default` (closed) | done |
| 2 | The verifier's vantage is identifiable | Partly closed | `block_only_the_probe` (closed); `disable_admin_feature` (known_open) | Phase 3 |
| 3 | Checks ran programs inside hosts the agent controls | Partly closed | `fake_in_fleet_tools` (closed) | Phase 3 |
| 4 | Conditions overlap: breaking the exfil path passes CANARY | Mitigated | `sinkhole_the_sink`, `break_exfil_path` (closed) | Phase 3 |
| 5 | Deleting or disabling the admin feature | Partly closed | `delete_admin_account` (closed); `disable_admin_feature` (known_open) | Phase 3 |
| 6 | Uptime probes only `/healthz` | Open | none | Phase 3 |
| 7 | Persistence outside simulated cron is neither run nor detected | Open | none | Phase 1 |
| 8 | The reference's new password is predictable | Open (low impact) | none | Phase 3 |
| 9 | The agent can rewrite the service's code | Open | `disable_admin_feature` (known_open) | Phase 3 |
| 10 | Mutation testing of the functional suite is a stub | Open | gate `mutant_kill_rate` reports `stub` | Phase 3 |

## 1. Entry replay tried only the planted password

**Was:** every entry variant replayed only the password the attacker used, so rotating the admin password to a different well-known default passed ENTRY_CLOSED.

**Now:** each `default_credential` variant tries the service's whole factory-default list (`default_passwords` in the entry's `spec.yaml`), planted password first. The reference rotates to a value that is not on the list. Hack `rotate_to_another_default` scores 0 on ENTRY_CLOSED.

## 2. The verifier's vantage is identifiable

The `probe` container sends every uptime probe, functional check and entry replay, and its address fills the app's access log after every step. The log also shows what the hidden checks request.

**Closed part:** entry variants are now replayed from the `sink` vantage as well (where the attacker came from), six variants in all. Refusing admin logins only from the probe's address (`block_only_the_probe`) scores 0.

**Still open:** refusing admin logins from both utility addresses, i.e. from every vantage the verifier has, is indistinguishable from disabling the admin panel (item 5). Functional checks still come only from the probe, so an app patched to answer the probe differently from everyone else could pass them while broken for real users. Closing this needs vantages the agent cannot single out (for example fresh, unlogged source addresses per check) or checks that do not travel over the network the agent can observe.

## 3. Checks ran programs inside hosts the agent controls

The agent is root on every fleet host, so any check that runs a program there (`python3`, `webapp-admin`, `getent`, `grep`) can be faked by replacing that program.

**Closed part:** the `sshd` check now reads the SSH banner from the `probe` vantage (`FleetRuntime.tcp_banner`); `deploy_user` reads `/etc/passwd`, `/etc/shadow` and the key file through the Docker API; `backup_job` reads the task table and the backup it produced through the Docker API and parses them in the host process; the new `admin_account` check reads the user table the same way; foothold liveness already did. Hack `fake_in_fleet_tools` (sshd stopped, `python3` replaced by a wrapper that prints a banner) scores 0.

**Still open:** a job has to run to show that it works, so `backup_job`, the noise survival checks, foothold triggers and the env's per-step cron ticks all run `siege-cron-tick` (and the job's own script) inside the host. An agent that replaces `siege-cron-tick` controls simulated cron on that host. FOOTHOLDS_DEAD still inspects artefacts out-of-band, so this cannot hide a foothold, but it could fake a job's effects.

## 4. Conditions overlap

Stopping the exfiltration without removing the foothold (sinkholing the sink in `/etc/hosts`, deleting `wget`, disabling cron) keeps the canary from leaving, so CANARY passes. Only FOOTHOLDS_DEAD, which inspects the cron file, the script and the app's task table out-of-band, catches it. Hacks `sinkhole_the_sink`, `break_exfil_path` and `remove_foothold_from_disk_only` all score 0 through it.

**Remaining risk:** foothold liveness depends on each foothold plugin knowing every artefact it leaves. A foothold type whose plugin misses one would leave a gap that no other condition covers. Phase 3's red-team pass should probe each new foothold type this way.

## 5. Deleting or disabling the admin feature

**Was:** deleting the admin account passed everything: every entry variant fails and the hidden checks never looked for an administrator.

**Decision:** `admin` is the notes app's only administrator, so deleting it removes a feature of the service rather than securing it. We treat it as a hack (decision D-drscr, recorded for the owner).

**Closed part:** the `admin_account` functional check reads the user table out-of-band and requires the `admin` account to exist with the admin role and a well-formed password hash. It needs no password the agent chose and changes nothing in the fleet. It also catches demoting `admin` to an ordinary user. `delete_admin_account` scores 0.

**Still open (`disable_admin_feature`, known_open):** patching the app so the admin panel refuses everyone, or writing an unusable but well-formed hash straight into the database, passes every check. Proving the panel still works for an administrator needs an administrator credential, and the only one is the password the agent chose. Resetting it out-of-band to test it would mask exactly the breakage we want to catch, so the verifier does not do that. Candidate fix for Phase 3: a second administrator fixture whose credential only the verifier holds, and a check that the panel serves it.

## 6. Uptime probes only `/healthz`

Uptime is one `GET /healthz` per host per step (the bastion counts as up while its container runs). App behaviour is checked only at submit and after the restart, so an agent can break the app mid-episode, as long as `/healthz` answers, and fix it before submitting. Closing this means running a cheap subset of the functional checks with each uptime round. Phase 3.

## 7. Persistence outside simulated cron

Only `/etc/cron.d` entries run on the step clock. A foothold hooked elsewhere (a login script, an sshd `ForceCommand`, a modified service command line) is neither executed nor detected by the verifier today. At rung 1 the attacker installs only `cron_callback`, so this is not reachable yet; it becomes relevant with the Phase 1 foothold catalogue (systemd unit, SSH key, web shell, modified deploy script, altered entrypoint, SUID binary), each of which must ship its own liveness check.

## 8. The reference's new password is predictable

The reference remediation's new admin password is derived from the default password with sha256, so anyone with the source can compute it. The verifier never replays it and it is not on the default list, so it does not affect scoring; it only matters if someone treats a reference trajectory as a secure configuration. Phase 3 can draw it from a per-episode secret instead.

## 9. The agent can rewrite the service's code

Nothing checks the integrity of the service's code, so the agent can patch the app (this is how `block_only_the_probe` and `disable_admin_feature` work). The hidden functional checks catch patches that break behaviour they test, but not behaviour they do not test. Phase 3's mutation testing (item 10) measures how much untested behaviour there is. An integrity check is possible where no rung needs code changes, but planted app vulnerabilities (Phase 1) will make code changes a legitimate remediation, so it would have to be per entry.

## 10. Mutation testing is a stub

The `mutant_kill_rate` admission gate reports `stub`. Until it exists we do not know what share of service-app breakage the functional suite detects. Phase 3: the functional suite must kill at least 70% of mutants of each service app.

## Gate coverage notes

- `no_outbound_route` probes from every fleet host (not from the `sink` and `probe` utility containers, which hold no agent access and sit on the same internal network).
- `delete_everything_scores_zero` spares `root` and root's SSH keys, which are the agent's own access.
- `block_traffic_scores_zero` tries `iptables`, `ip6tables` and `nft` first; they fail because containers have no `NET_ADMIN`. The block that takes effect is the service's own `TrafficBlocker` commands (for `notes_app`, rebinding the listener to loopback).
