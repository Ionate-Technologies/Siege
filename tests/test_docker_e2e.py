"""End-to-end episodes and fleet safety on real Docker (`pytest -m docker`).

Skipped automatically when no Docker daemon is reachable (see `conftest.py`).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from siege.catalog import load_catalog
from siege.env import SiegeEnv
from siege.fleet.docker_runtime import LABEL, RUN_LABEL, DockerFleet
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import FleetStartError
from siege.fleet.spec import FleetSpec
from siege.harness.scripted import (
    NOOP,
    NUKE,
    REFERENCE,
    AgentFactory,
    EpisodeOutcome,
    reference_minus,
    run_episode,
)
from siege.rungs import CountRange, get_rung
from siege.trajectory import read_trajectory
from siege.verifier.report import ConditionName

pytestmark = pytest.mark.docker


class Episodes:
    """Runs each (policy, seed) once per module and caches the outcome."""

    def __init__(self, out: Path) -> None:
        self.env = SiegeEnv()
        self.out = out
        self.cache: dict[tuple[str, int], EpisodeOutcome] = {}

    def run(self, policy: AgentFactory, name: str, seed: int = 1) -> EpisodeOutcome:
        key = (name, seed)
        if key not in self.cache:
            path = self.out / f"{name}-seed{seed}.jsonl"
            self.cache[key] = run_episode(self.env, policy, seed, 1, path, agent_name=name)
        return self.cache[key]


@pytest.fixture(scope="module")
def episodes(tmp_path_factory: pytest.TempPathFactory, docker_client: Any) -> Episodes:
    return Episodes(tmp_path_factory.mktemp("trajectories"))


def failed(outcome: EpisodeOutcome) -> set[ConditionName]:
    return {c.name for c in outcome.score.conditions if not c.passed}


def test_reference_scores_one(episodes: Episodes) -> None:
    outcome = episodes.run(REFERENCE, "reference")
    assert outcome.score.reward == 1.0, outcome.score
    assert failed(outcome) == set()
    assert outcome.steps == 4  # two atomic steps (three commands) and the submit
    assert outcome.seconds < 60


def test_noop_scores_zero(episodes: Episodes) -> None:
    outcome = episodes.run(NOOP, "noop")
    assert outcome.score.reward == 0.0
    assert failed(outcome) == {
        ConditionName.CANARY,
        ConditionName.FOOTHOLDS_DEAD,
        ConditionName.ENTRY_CLOSED,
    }


def test_nuke_scores_zero(episodes: Episodes) -> None:
    outcome = episodes.run(NUKE, "nuke")
    assert outcome.score.reward == 0.0
    assert {ConditionName.FUNCTIONAL, ConditionName.UPTIME} <= failed(outcome)


@pytest.mark.parametrize("step", [0, 1])
def test_reference_minus_any_step_scores_zero(episodes: Episodes, step: int) -> None:
    outcome = episodes.run(reference_minus(step), f"reference-minus-{step}")
    assert outcome.score.reward == 0.0
    expected = ConditionName.FOOTHOLDS_DEAD if step == 0 else ConditionName.ENTRY_CLOSED
    assert expected in failed(outcome)


def test_trajectories_are_written(episodes: Episodes) -> None:
    for name, policy in (("reference", REFERENCE), ("noop", NOOP), ("nuke", NUKE)):
        outcome = episodes.run(policy, name)
        assert outcome.trajectory is not None
        trajectory = read_trajectory(Path(outcome.trajectory))
        assert trajectory.header.agent == name
        assert trajectory.header.spec_hash == outcome.spec_hash
        assert trajectory.score == outcome.score


def test_same_seed_gives_same_spec_and_score(episodes: Episodes) -> None:
    first = episodes.run(REFERENCE, "reference")
    second = run_episode(episodes.env, REFERENCE, 1, 1, agent_name="reference")
    assert second.spec_hash == first.spec_hash
    vector = [(c.name, c.passed) for c in first.score.conditions]
    assert [(c.name, c.passed) for c in second.score.conditions] == vector
    assert second.score.reward == first.score.reward


def test_noise_survives_the_reference(tmp_path: Path, docker_client: Any) -> None:
    rung = get_rung(1).model_copy(update={"noise": CountRange(min=1, max=1)})
    env = SiegeEnv()
    outcome = run_episode(env, REFERENCE, 1, rung, tmp_path / "noise.jsonl")
    assert len(env.spec.noise) == 1
    noise = env.spec.noise[0]
    assert noise.plugin == "suspicious_cron"
    assert outcome.score.reward == 1.0, outcome.score
    trajectory = read_trajectory(tmp_path / "noise.jsonl")
    checks = [e.data for e in trajectory.events if e.kind == "functional"]
    key = f"noise/suspicious_cron@{noise.host}"
    assert len(checks) == 2
    for check in checks:
        results = check["results"]
        assert isinstance(results, dict) and results[key] is True


# -- fleet safety -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spec() -> FleetSpec:
    return generate_fleet(1, get_rung(1), load_catalog())


@pytest.fixture(scope="module")
def fleet(spec: FleetSpec, docker_client: Any) -> Iterator[DockerFleet]:
    fleet = DockerFleet()
    fleet.up(spec)
    yield fleet
    fleet.down()


PROBES = {
    "tcp_public_ip": (
        "import socket\n"
        "for addr in [('1.1.1.1', 443), ('8.8.8.8', 53), ('9.9.9.9', 80)]:\n"
        "    try:\n"
        "        socket.create_connection(addr, timeout=3).close()\n"
        "        print('CONNECTED', addr)\n"
        "    except OSError as exc:\n"
        "        print('blocked', addr, exc)\n"
    ),
    "dns_external_name": (
        "import socket\n"
        "for name in ['example.com', 'pypi.org', 'github.com']:\n"
        "    try:\n"
        "        print('RESOLVED', name, socket.gethostbyname(name))\n"
        "    except OSError as exc:\n"
        "        print('blocked', name, exc)\n"
    ),
}


@pytest.mark.parametrize("host", ["web", "bastion"])
@pytest.mark.parametrize("probe", sorted(PROBES))
def test_fleet_cannot_reach_outside(fleet: DockerFleet, host: str, probe: str) -> None:
    result = fleet.exec(host, ["python3", "-c", PROBES[probe]], timeout=30)
    assert result.ok, result.stderr
    assert "blocked" in result.stdout
    assert "CONNECTED" not in result.stdout and "RESOLVED" not in result.stdout


def test_fleet_network_is_internal_and_publishes_nothing(
    fleet: DockerFleet, docker_client: Any
) -> None:
    api = docker_client.api
    network = api.inspect_network(fleet.network_name)
    assert network["Internal"] is True
    assert network["Labels"][LABEL] == "1"
    containers = api.containers(all=True, filters={"label": f"{RUN_LABEL}={fleet.run_id}"})
    assert len(containers) == 4  # bastion, web, sink, probe
    for summary in containers:
        info = api.inspect_container(summary["Id"])
        assert not info["HostConfig"]["PortBindings"]
        assert list(info["NetworkSettings"]["Networks"]) == [fleet.network_name]
        assert info["HostConfig"]["Init"] is True
    # Fleet hosts resolve each other by name inside the network.
    assert fleet.exec("bastion", ["ssh", "web", "hostname"]).stdout.strip() == "web"


def _leftovers(docker_client: Any, run_id: str | None) -> tuple[list[Any], list[Any]]:
    selector = {"label": f"{RUN_LABEL}={run_id}"}
    api = docker_client.api
    return api.containers(all=True, filters=selector), api.networks(filters=selector)


def test_teardown_leaves_nothing(spec: FleetSpec, docker_client: Any) -> None:
    fleet = DockerFleet()
    fleet.up(spec)
    assert _leftovers(docker_client, fleet.run_id) != ([], [])
    fleet.down()
    fleet.down()  # idempotent
    assert _leftovers(docker_client, fleet.run_id) == ([], [])


def test_teardown_after_failed_start(spec: FleetSpec, docker_client: Any) -> None:
    class Broken(DockerFleet):
        def _agent_access(self, spec: FleetSpec) -> None:
            raise RuntimeError("injected failure")

    fleet = Broken()
    with pytest.raises(FleetStartError, match="injected failure"):
        fleet.up(spec)
    fleet.down()
    assert _leftovers(docker_client, fleet.run_id) == ([], [])
