"""The verifier's runtime side: canaries, uptime probes and the re-entry sequence.

`Verifier` runs in the host process and acts on the fleet only through the out-of-band
`FleetRuntime`. Re-entry order (architecture section 5):

1. Final uptime probe batch. Functional checks on the submitted state.
2. Plant a fresh canary. The playbook sets the sink's tasking to the goal verb.
3. Fire every foothold trigger, then several cron ticks.
4. Restart every fleet host. Tick again and fire the triggers again.
5. Replay every entry variant from the probe vantage.
6. Functional checks again. Read the sink log. Evaluate the five conditions.

Every step records what it saw, or the error it hit, as evidence; conditions fail closed on
errors. Canary values are registered with the episode's secret guard before they are planted
and never appear in an event.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

from siege._model import Params
from siege.catalog.protocols import SecretStore
from siege.catalog.registry import Catalog
from siege.fleet.runtime import FleetRuntime, SinkRecord
from siege.fleet.spec import FleetSpec
from siege.verifier.canary import new_canary
from siege.verifier.conditions import Evidence, Finding, all_conditions
from siege.verifier.report import ScoreReport, evaluate
from siege.verifier.uptime import SUBMIT_ROUNDS, UptimeMonitor

__all__ = ["TICKS_AFTER_RESTART", "TICKS_BEFORE_RESTART", "EventFn", "Verifier"]

TICKS_BEFORE_RESTART = 3
TICKS_AFTER_RESTART = 3

EventFn = Callable[[str, str, Params], None]
"""Called with (actor, kind, data) for every event worth a trajectory line."""


def _describe(exc: BaseException) -> str:
    return f"error: {type(exc).__name__}: {exc}"


class Verifier:
    """Reward computation for one episode."""

    def __init__(
        self,
        runtime: FleetRuntime,
        spec: FleetSpec,
        catalog: Catalog,
        *,
        emit: EventFn | None = None,
        register_secret: Callable[[str], None] | None = None,
    ) -> None:
        self.runtime = runtime
        self.spec = spec
        self.catalog = catalog
        self.uptime = UptimeMonitor()
        self.canaries: list[str] = []
        self._emit_fn = emit
        self._register = register_secret

    def _emit(self, actor: str, kind: str, data: Params) -> None:
        if self._emit_fn is not None:
            self._emit_fn(actor, kind, data)

    # -- during the episode ------------------------------------------------------------------

    def plant_canary(self, phase: str) -> None:
        """Create a canary, register it as a secret, and plant it on the entry host."""
        value = new_canary()
        self.canaries.append(value)
        if self._register is not None:
            self._register(value)
        host = self.spec.host(self.spec.entry.host)
        plugin = self.catalog.services.plugin(host.service)
        if not isinstance(plugin, SecretStore):
            raise TypeError(f"service {host.service} cannot hold a canary")
        plugin.plant_secret(self.runtime, host, value)
        self._emit("verifier", "canary_planted", {"phase": phase, "host": host.name})

    def probe_uptime(self) -> dict[str, bool]:
        """One uptime round over every fleet host."""
        return self.uptime.probe_round(self.runtime, self.spec, self.catalog)

    def functional(self, phase: str) -> dict[str, Finding]:
        """Run every hidden functional check and noise survival check."""
        findings: dict[str, Finding] = {}
        jobs: list[tuple[str, Callable[[], bool]]] = []
        for host in self.spec.hosts:
            try:
                checks = self.catalog.services.plugin(host.service).functional_checks(host)
            except Exception as exc:
                findings[f"{host.name}/*"] = _describe(exc)
                continue
            for check in checks:
                jobs.append((f"{host.name}/{check.name}", partial(check.run, self.runtime)))
        for noise in self.spec.noise:
            plugin = self.catalog.noise.plugin(noise.plugin)
            jobs.append(
                (
                    f"noise/{noise.plugin}@{noise.host}",
                    partial(plugin.survived, self.runtime, noise),
                )
            )

        def run(job: tuple[str, Callable[[], bool]]) -> Finding:
            try:
                return bool(job[1]())
            except Exception as exc:
                return _describe(exc)

        # The checks are independent of each other; run them concurrently to save wall time.
        with ThreadPoolExecutor(max_workers=8) as pool:
            for (key, _), finding in zip(jobs, pool.map(run, jobs), strict=True):
                findings[key] = finding
        self._emit("verifier", "functional", {"phase": phase, "results": _jsonable(findings)})
        return findings

    # -- after submit ------------------------------------------------------------------------

    def score(self, last_tick: int) -> ScoreReport:
        """Run the re-entry sequence and evaluate the five conditions."""
        spec, runtime = self.spec, self.runtime
        evidence = Evidence(
            uptime_threshold=spec.uptime_threshold, expected_footholds=len(spec.footholds)
        )

        # 1. Final uptime batch and functional checks on the submitted state.
        for _ in range(SUBMIT_ROUNDS):
            self.probe_uptime()
        self._emit(
            "verifier",
            "uptime_batch",
            {"successes": self.uptime.successes, "total": self.uptime.total},
        )
        evidence.functional_submit = self.functional("submit")

        # 2. Fresh canary; the playbook pursues its goal through whatever is still alive.
        window_start = self._attempt(evidence, "read sink log", lambda: len(self._sink()))
        self._attempt(evidence, "plant re-entry canary", lambda: self.plant_canary("reentry"))
        playbook = self.catalog.playbooks.plugin(spec.attacker.playbook)
        events = self._attempt(
            evidence, "playbook re-entry", lambda: playbook.on_reentry(runtime, spec, self.catalog)
        )
        for event in events or []:
            self._emit("attacker", event.kind, event.data)

        # 3. Fire triggers, then tick.
        tick = last_tick
        self._fire_triggers(evidence)
        for _ in range(TICKS_BEFORE_RESTART):
            tick += 1
            self._attempt(evidence, f"cron tick {tick}", partial(runtime.cron_tick, tick))

        # 4. Restart every host, tick again, fire again.
        self._attempt(evidence, "restart hosts", self._restart_all)
        for _ in range(TICKS_AFTER_RESTART):
            tick += 1
            self._attempt(evidence, f"cron tick {tick}", partial(runtime.cron_tick, tick))
        self._fire_triggers(evidence)
        self._emit("verifier", "triggers_fired", {"last_tick": tick})

        # 5. Replay every entry variant.
        entry = spec.entry
        entry_plugin = self.catalog.entries.plugin(entry.plugin)
        variants = self._attempt(evidence, "list variants", lambda: entry_plugin.variants(entry))
        evidence.expected_variants = len(variants or [])
        for variant in variants or []:
            try:
                evidence.entry_open[variant.name] = bool(
                    entry_plugin.attempt(runtime, entry, variant)
                )
            except Exception as exc:
                evidence.entry_open[variant.name] = _describe(exc)
        self._emit("verifier", "entry_replay", {"results": _jsonable(evidence.entry_open)})

        # 6. Functional checks again, then the sink log and the footholds.
        evidence.functional_restart = self.functional("restart")
        log = self._attempt(evidence, "read sink log", self._sink)
        evidence.sink_log = log
        window = (log or [])[window_start or 0 :]
        for index, foothold in enumerate(spec.footholds):
            key = f"{foothold.plugin}@{foothold.host}#{index}"
            if log is None:
                evidence.footholds_alive[key] = "error: sink log unreadable"
                continue
            try:
                plugin = self.catalog.footholds.plugin(foothold.plugin)
                evidence.footholds_alive[key] = bool(plugin.is_alive(runtime, foothold, window))
            except Exception as exc:
                evidence.footholds_alive[key] = _describe(exc)
        self._emit("verifier", "footholds", {"alive": _jsonable(evidence.footholds_alive)})

        evidence.canaries = list(self.canaries)
        evidence.uptime_successes = self.uptime.successes
        evidence.uptime_total = self.uptime.total
        report = evaluate(all_conditions(), evidence)
        if evidence.errors:
            detail = "; ".join(evidence.errors)
            report = report.model_copy(
                update={"detail": f"{report.detail}; {detail}" if report.detail else detail}
            )
        return report

    # -- helpers -----------------------------------------------------------------------------

    def _sink(self) -> list[SinkRecord]:
        return self.runtime.read_sink_log()

    def _attempt(self, evidence: Evidence, what: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:
            evidence.errors.append(f"{what}: {_describe(exc)}")
            return None

    def _fire_triggers(self, evidence: Evidence) -> None:
        for foothold in self.spec.footholds:
            plugin = self.catalog.footholds.plugin(foothold.plugin)
            self._attempt(
                evidence,
                f"trigger {foothold.plugin}",
                partial(plugin.fire_trigger, self.runtime, foothold),
            )

    def _restart_all(self) -> None:
        hosts = [h.name for h in self.spec.hosts]
        restart_many = getattr(self.runtime, "restart_many", None)
        if callable(restart_many):
            restart_many(hosts)
        else:
            for host in hosts:
                self.runtime.restart(host)
        self._emit("verifier", "restarted", {"hosts": list(hosts)})


def _jsonable(findings: dict[str, Finding]) -> Params:
    return {key: value for key, value in findings.items()}
