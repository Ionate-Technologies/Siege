"""Uptime ratio maths and probe rounds (no Docker needed)."""

from __future__ import annotations

from factories import make_spec

from siege.catalog import load_catalog
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import HttpResult
from siege.verifier.uptime import UptimeMonitor


def test_ratio_and_threshold() -> None:
    monitor = UptimeMonitor()
    assert monitor.ratio == 0.0
    assert not monitor.passes(0.95)
    for _ in range(19):
        monitor.record("web", True)
    monitor.record("web", False)
    assert monitor.total == 20
    assert monitor.ratio == 0.95
    assert monitor.passes(0.95)
    monitor.record("bastion", False)
    assert not monitor.passes(0.95)
    assert monitor.per_host["bastion"] == [False]


def test_probe_round_uses_service_probes_and_fails_closed() -> None:
    spec = make_spec(
        hosts=(
            make_spec().hosts[0],
            make_spec()
            .hosts[1]
            .model_copy(
                update={
                    "params": {
                        "port": 8080,
                        "ops_user": "ops",
                        "ops_password": "pw",
                        "deploy_user": "deploy",
                        "backup_schedule": "*/3 * * * *",
                        "fixture_records": 8,
                    }
                }
            ),
        )
    )
    fleet = FakeFleet()
    fleet.up(spec)
    monitor = UptimeMonitor()
    catalog = load_catalog()
    assert monitor.probe_round(fleet, spec, catalog) == {"bastion": True, "web": False}
    fleet.add_http_response("web", "/healthz", HttpResult(status=200, body="ok"))
    assert monitor.probe_round(fleet, spec, catalog) == {"bastion": True, "web": True}
    fleet.stop("bastion")
    assert monitor.probe_round(fleet, spec, catalog)["bastion"] is False
    assert (monitor.successes, monitor.total) == (4, 6)
