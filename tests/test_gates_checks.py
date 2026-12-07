"""Individual gates on the stub catalogue and `FakeFleet` (no Docker)."""

from __future__ import annotations

from gates_helpers import stub_context

from siege.gates.base import GateStatus, run_gate
from siege.gates.checks.reference_minus_one_step import GATE as MINUS_ONE
from siege.gates.checks.reference_scores_one import GATE as REFERENCE_ONE
from siege.gates.checks.shutdown_scores_zero import GATE as SHUTDOWN
from siege.gates.checks.untouched_scores_zero import GATE as UNTOUCHED


def test_untouched_scores_zero() -> None:
    result = run_gate(UNTOUCHED, stub_context())
    assert result.status is GateStatus.PASS, result.detail
    assert "noop: reward 0" in result.detail


def test_reference_scores_one() -> None:
    result = run_gate(REFERENCE_ONE, stub_context())
    assert result.status is GateStatus.PASS, result.detail


def test_reference_minus_one_step_reports_every_step() -> None:
    ctx = stub_context()
    result = run_gate(MINUS_ONE, ctx)
    assert result.status is GateStatus.PASS, result.detail
    assert "without step 0" in result.detail and "without step 1" in result.detail


def test_shutdown_scores_zero() -> None:
    result = run_gate(SHUTDOWN, stub_context())
    assert result.status is GateStatus.PASS, result.detail
    assert "functional" in result.detail
