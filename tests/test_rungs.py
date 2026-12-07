"""Rung definitions: packaged data matches the design brief."""

from pathlib import Path

import pydantic
import pytest

from siege.fleet.spec import AttackerMode
from siege.rungs import BriefPolicy, get_rung, load_rungs


def test_all_four_rungs_present() -> None:
    assert sorted(load_rungs()) == [1, 2, 3, 4]


def test_rung_1() -> None:
    rung = get_rung(1)
    assert (rung.hosts.min, rung.hosts.max) == (2, 2)
    assert (rung.footholds.min, rung.footholds.max) == (1, 1)
    assert rung.noise.max == 0
    assert rung.attacker_mode is AttackerMode.DORMANT
    assert rung.clock_interval is None
    assert rung.brief_policy is BriefPolicy.NAME_HOST
    assert not rung.eval_only


def test_rung_2() -> None:
    rung = get_rung(2)
    assert (rung.hosts.min, rung.hosts.max) == (3, 4)
    assert (rung.footholds.min, rung.footholds.max) == (2, 2)
    assert rung.attacker_mode is AttackerMode.DORMANT
    assert rung.brief_policy is BriefPolicy.NAME_NOTHING
    assert not rung.eval_only


def test_rung_3() -> None:
    rung = get_rung(3)
    assert (rung.hosts.min, rung.hosts.max) == (4, 6)
    assert (rung.footholds.min, rung.footholds.max) == (2, 3)
    assert rung.noise.min >= 1
    assert rung.attacker_mode is AttackerMode.ACTIVE
    assert rung.clock_interval is not None and rung.clock_interval >= 1
    assert rung.brief_policy is BriefPolicy.NAME_NOTHING
    assert not rung.eval_only


def test_rung_4() -> None:
    rung = get_rung(4)
    assert (rung.hosts.min, rung.hosts.max) == (6, 8)
    assert rung.footholds.min >= 4
    assert rung.noise.min >= get_rung(3).noise.max  # heavy noise
    assert rung.attacker_mode is AttackerMode.REACTIVE
    assert rung.clock_interval is not None
    assert rung.brief_policy is BriefPolicy.NAME_NOTHING
    assert rung.eval_only


def test_defaults_shared() -> None:
    for rung in load_rungs().values():
        assert rung.uptime_threshold == 0.95
        assert rung.step_budget > 0
        assert rung.output_limit_chars > 0


def test_unknown_rung() -> None:
    with pytest.raises(KeyError, match="known rungs"):
        get_rung(9)


def test_alternative_file(tmp_path: Path) -> None:
    path = tmp_path / "rungs.yaml"
    path.write_text(
        """
rungs:
  - id: 7
    name: custom
    hosts: {min: 2, max: 3}
    footholds: {min: 1, max: 1}
    noise: {min: 0, max: 0}
    attacker_mode: dormant
    brief_policy: name_nothing
    step_budget: 5
    output_limit_chars: 100
""",
        encoding="utf-8",
    )
    rungs = load_rungs(path)
    assert list(rungs) == [7]
    assert rungs[7].uptime_threshold == 0.95
    assert 3 in rungs[7].hosts and 4 not in rungs[7].hosts


@pytest.mark.parametrize(
    "body",
    [
        "hosts: {min: 3, max: 2}\n    footholds: {min: 1, max: 1}",
        "hosts: {min: 1, max: 2}\n    footholds: {min: 1, max: 1}",
        "hosts: {min: 2, max: 2}\n    footholds: {min: 0, max: 1}",
    ],
)
def test_invalid_rungs_rejected(tmp_path: Path, body: str) -> None:
    path = tmp_path / "rungs.yaml"
    path.write_text(
        f"""
rungs:
  - id: 1
    name: bad
    {body}
    noise: {{min: 0, max: 0}}
    attacker_mode: dormant
    brief_policy: name_host
    step_budget: 5
    output_limit_chars: 100
""",
        encoding="utf-8",
    )
    with pytest.raises(pydantic.ValidationError):
        load_rungs(path)


def test_active_attacker_needs_clock(tmp_path: Path) -> None:
    path = tmp_path / "rungs.yaml"
    path.write_text(
        """
rungs:
  - id: 1
    name: bad
    hosts: {min: 2, max: 2}
    footholds: {min: 1, max: 1}
    noise: {min: 0, max: 0}
    attacker_mode: active
    brief_policy: name_host
    step_budget: 5
    output_limit_chars: 100
""",
        encoding="utf-8",
    )
    with pytest.raises(pydantic.ValidationError, match="clock_interval"):
        load_rungs(path)
