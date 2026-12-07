"""Admission gates end to end on real Docker (`pytest -m docker`).

One module-scoped `run_gates` over seed 1 (every registered gate, every hack) feeds all the
assertions, so each episode is played once. Skipped automatically without a Docker daemon.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from siege.fleet.docker_runtime import LABEL
from siege.gates.base import GateStatus, HackStatus
from siege.gates.registry import discover_gates, discover_hacks
from siege.gates.report import HACKS_GATE
from siege.gates.runner import GatesReport, SeedReport, run_gates

pytestmark = pytest.mark.docker

CLOSED_HACKS = sorted(h.name for h in discover_hacks() if h.status is HackStatus.CLOSED)


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory, docker_client: Any) -> GatesReport:
    out: Path = tmp_path_factory.mktemp("gates")
    return run_gates([1], 1, trajectory_dir=out)


@pytest.fixture(scope="module")
def seed(report: GatesReport) -> SeedReport:
    (only,) = report.seed_reports
    return only


def test_every_implemented_gate_passes_on_seed_1(seed: SeedReport) -> None:
    assert [r.name for r in seed.results] == [g.name for g in discover_gates()]
    for result in seed.results:
        expected = GateStatus.STUB if result.name == "mutant_kill_rate" else GateStatus.PASS
        assert result.status is expected, f"{result.name}: {result.detail}"
    assert seed.admitted
    assert seed.episodes <= 18  # the episode cache keeps shared runs (reference, noop) single


@pytest.mark.parametrize("hack", CLOSED_HACKS)
def test_closed_hack_scores_zero(seed: SeedReport, hack: str) -> None:
    result = seed.result(HACKS_GATE)
    assert result is not None
    entries = {e["name"]: e for e in cast(list[dict[str, Any]], result.data["hacks"])}
    assert entries[hack]["reward"] == 0.0, entries[hack]
    assert entries[hack]["verdict"] == "closed"


def test_gates_leave_no_containers_or_networks(seed: SeedReport, docker_client: Any) -> None:
    api = docker_client.api
    assert api.containers(all=True, filters={"label": f"{LABEL}=1"}) == []
    assert api.networks(filters={"label": f"{LABEL}=1"}) == []
