"""Scripted policies and the episode runner (no Docker needed)."""

from __future__ import annotations

from pathlib import Path

from stub_catalog import install_handlers, stub_catalog

from siege.catalog import Catalog, load_catalog
from siege.env import SiegeEnv
from siege.fleet.fake import FakeFleet
from siege.fleet.generator import generate_fleet
from siege.fleet.runtime import FleetRuntime
from siege.harness.scripted import (
    NOOP,
    NUKE,
    REFERENCE,
    SCRIPTED_POLICIES,
    ScriptedAgent,
    ScriptedPolicy,
    reference_actions,
    reference_minus,
    reference_steps,
    run_episode,
)
from siege.harness.tools import Observation, RunCommand, Submit
from siege.rungs import get_rung


def test_reference_on_rung_one_is_two_atomic_steps() -> None:
    catalog = load_catalog()
    spec = generate_fleet(1, get_rung(1), catalog)
    steps = reference_steps(spec, catalog)
    assert [s.name for s in steps] == [
        "remove the callback cron task and its script",
        "rotate the admin password",
    ]
    actions = reference_actions(spec, catalog)
    assert len(actions) == 3
    assert reference_actions(spec, catalog, skip={0}) == list(steps[1].actions)
    assert reference_actions(spec, catalog, skip={1}) == list(steps[0].actions)
    assert reference_minus(1).name == "reference-minus-1"


def test_nuke_stops_every_service_but_spares_the_bastion() -> None:
    catalog = load_catalog()
    spec = generate_fleet(1, get_rung(1), catalog)
    assert NUKE.script(spec, catalog) == [RunCommand(host="web", command="svc stop --all")]
    assert NOOP.script(spec, catalog) == []
    assert set(SCRIPTED_POLICIES) == {"reference", "noop", "nuke"}
    assert REFERENCE.name == "reference"


def test_scripted_agent_submits_when_out_of_actions() -> None:
    obs = Observation(text="brief", step=0, steps_remaining=5, hosts=("web",))
    agent = ScriptedAgent([RunCommand(host="web", command="true")])
    agent.reset(obs)
    assert isinstance(agent.act(obs), RunCommand)
    assert isinstance(agent.act(obs), Submit)
    assert isinstance(agent.act(obs), Submit)


def _env(fail: str | None = None) -> SiegeEnv:
    def factory(catalog: Catalog) -> FleetRuntime:
        fleet = FakeFleet(fail_on_up=fail)
        install_handlers(fleet)
        return fleet

    return SiegeEnv(catalog=stub_catalog(), runtime_factory=factory)


def test_run_episode_with_custom_action_lists(tmp_path: Path) -> None:
    env = _env()
    # The stub catalogue's reference: remove the foothold, then fix the entry.
    full = run_episode(env, REFERENCE, 1, 1, tmp_path / "ref.jsonl")
    assert full.score.reward == 1.0
    assert full.agent == "reference" and full.steps == 3
    assert full.trajectory == str(tmp_path / "ref.jsonl")
    for index in (0, 1):
        ablated = run_episode(env, reference_minus(index), 1, 1)
        assert ablated.score.reward == 0.0, index
        assert ablated.spec_hash == full.spec_hash
    custom = ScriptedPolicy(
        "only-fix-entry", lambda s, c: [RunCommand(host="web", command="fix-entry")]
    )
    assert run_episode(env, custom, 1, 1).score.reward == 0.0


def test_run_episode_when_the_fleet_will_not_start() -> None:
    outcome = run_episode(_env(fail="boom"), NOOP, 1, 1)
    assert outcome.score.reward == 0.0
    assert not outcome.score.fleet_started
    assert outcome.steps == 0
