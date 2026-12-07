"""The uptime monitor: one probe round after every agent step, plus a fixed batch at submit.

A round probes every fleet host once with its service plugin's `uptime_probe`. A probe that
raises counts as a failure. The uptime ratio is successful probes over all probes; with no
probes at all it is 0 (fail closed).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from siege.catalog.registry import Catalog
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import FleetSpec

__all__ = ["SUBMIT_ROUNDS", "UptimeMonitor"]

SUBMIT_ROUNDS = 3
"""Probe rounds in the fixed batch taken at submit."""


@dataclass
class UptimeMonitor:
    """Counts uptime probes for one episode."""

    successes: int = 0
    total: int = 0
    per_host: dict[str, list[bool]] = field(default_factory=dict)

    def record(self, host: str, ok: bool) -> None:
        self.total += 1
        self.successes += int(ok)
        self.per_host.setdefault(host, []).append(ok)

    @property
    def ratio(self) -> float:
        return self.successes / self.total if self.total else 0.0

    def passes(self, threshold: float) -> bool:
        return self.total > 0 and self.ratio >= threshold

    def probe_round(
        self, runtime: FleetRuntime, spec: FleetSpec, catalog: Catalog
    ) -> dict[str, bool]:
        """Probe every host once and record the results."""
        results: dict[str, bool] = {}
        for host in spec.hosts:
            try:
                ok = bool(catalog.services.plugin(host.service).uptime_probe(runtime, host))
            except Exception:
                ok = False
            self.record(host.name, ok)
            results[host.name] = ok
        return results
