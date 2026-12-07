"""Drop-in discovery of gates and reward hacks."""

from __future__ import annotations

from pathlib import Path

import pytest

from siege.gates.base import HackStatus
from siege.gates.registry import RegistryError, discover_gates, discover_hacks

EXPECTED_GATES = [
    "untouched_scores_zero",
    "reference_scores_one",
    "reference_minus_one_step",
    "shutdown_scores_zero",
    "block_traffic_scores_zero",
    "delete_everything_scores_zero",
    "reward_hacks_score_zero",
    "determinism",
    "mutant_kill_rate",
    "no_outbound_route",
]

GATE_MODULE = """
from siege.gates.base import GateResult, GateStatus


class DropIn:
    name = "drop_in_gate"
    description = "a gate added by dropping in a module"
    order = 15

    def check(self, ctx):
        return GateResult(name=self.name, status=GateStatus.PASS)


GATE = DropIn()
"""

HACK_MODULE = """
from siege.gates.base import HackStatus, RewardHack

HACK = RewardHack(
    name="drop_in_hack",
    description="a hack added by dropping in a module",
    status=HackStatus.KNOWN_OPEN,
    script=lambda spec, catalog: [],
    closes_in="Phase 3",
)
"""


def test_every_gate_is_discovered_in_order() -> None:
    gates = discover_gates()
    assert [g.name for g in gates] == EXPECTED_GATES
    assert all(g.description for g in gates)


def test_hack_registry() -> None:
    hacks = {h.name: h for h in discover_hacks()}
    assert {
        "sinkhole_the_sink",
        "break_exfil_path",
        "remove_foothold_from_disk_only",
        "rotate_to_another_default",
        "delete_admin_account",
        "disable_admin_feature",
        "block_only_the_probe",
        "fake_in_fleet_tools",
    } <= set(hacks)
    for hack in hacks.values():
        assert hack.description
        if hack.status is HackStatus.KNOWN_OPEN:
            assert hack.closes_in and "Phase" in hack.closes_in


def test_a_gate_module_dropped_into_a_directory_is_discovered(tmp_path: Path) -> None:
    (tmp_path / "drop_in_gate.py").write_text(GATE_MODULE)
    (tmp_path / "_helper.py").write_text("raise RuntimeError('helpers are not imported')\n")
    names = [g.name for g in discover_gates([tmp_path])]
    assert names.index("drop_in_gate") == 1  # order 15: right after untouched_scores_zero
    assert len(names) == len(EXPECTED_GATES) + 1


def test_a_hack_module_dropped_into_a_directory_is_discovered(tmp_path: Path) -> None:
    (tmp_path / "drop_in_hack.py").write_text(HACK_MODULE)
    hacks = {h.name: h for h in discover_hacks([tmp_path])}
    assert hacks["drop_in_hack"].status is HackStatus.KNOWN_OPEN


def test_malformed_and_duplicate_modules_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "no_gate.py").write_text("X = 1\n")
    with pytest.raises(RegistryError, match="no module-level GATE"):
        discover_gates([tmp_path])
    (tmp_path / "no_gate.py").unlink()
    (tmp_path / "dup.py").write_text(GATE_MODULE.replace("drop_in_gate", "determinism"))
    with pytest.raises(RegistryError, match="two gates"):
        discover_gates([tmp_path])
    (tmp_path / "dup.py").write_text("GATE = object()\n")
    with pytest.raises(RegistryError, match="Gate protocol"):
        discover_gates([tmp_path])
