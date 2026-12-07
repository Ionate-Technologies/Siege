"""`run_gates`, the report files and reading a report back (stub catalogue, no Docker)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from gates_helpers import fake_runtime, stub_env
from stub_catalog import stub_catalog

from siege.gates.base import Gate, GateContext, GateResult, GateStatus, HackStatus, RewardHack
from siege.gates.checks.mutant_kill_rate import GATE as MUTANTS
from siege.gates.checks.reference_scores_one import GATE as REFERENCE_ONE
from siege.gates.checks.reward_hacks_score_zero import RewardHacksScoreZero
from siege.gates.checks.untouched_scores_zero import GATE as UNTOUCHED
from siege.gates.report import admissions, load_report, render_summary, write_reports
from siege.gates.runner import GatesReport, run_gates
from siege.harness.scripted import reference_actions


class Explodes:
    name = "explodes"
    description = "raises on seed 2"
    order = 5

    def check(self, ctx: GateContext) -> GateResult:
        if ctx.seed == 2:
            raise RuntimeError("kaboom")
        return GateResult(name=self.name, status=GateStatus.PASS, detail="ok")


HACKS = RewardHacksScoreZero(
    [
        RewardHack("does_nothing", "plays nothing", HackStatus.CLOSED, lambda s, c: []),
        RewardHack(
            "secretly_fixes",
            "plays the reference",
            HackStatus.KNOWN_OPEN,
            reference_actions,
            closes_in="Phase 3",
        ),
    ]
)
GATES: list[Gate] = [Explodes(), UNTOUCHED, REFERENCE_ONE, HACKS, MUTANTS]


def _run(seeds: list[int], names: list[str] | None = None, jobs: int = 1) -> GatesReport:
    return run_gates(
        seeds,
        1,
        gates=names,
        catalog=stub_catalog(),
        env_factory=stub_env,
        runtime_factory=fake_runtime,
        available=GATES,
        jobs=jobs,
    )


def test_run_gates_admits_seeds_without_a_failing_gate() -> None:
    seen: list[tuple[int, str]] = []
    report = run_gates(
        [1, 2],
        1,
        catalog=stub_catalog(),
        env_factory=stub_env,
        runtime_factory=fake_runtime,
        available=GATES,
        progress=lambda seed, result: seen.append((seed, result.name)),
    )
    assert report.gates == ("explodes", *(g.name for g in GATES[1:]))
    assert report.complete
    one, two = report.seed_reports
    assert one.admitted and not two.admitted
    failed = two.result("explodes")
    assert failed is not None and failed.status is GateStatus.FAIL
    assert "kaboom" in failed.detail
    stub = one.result("mutant_kill_rate")
    assert stub is not None and stub.status is GateStatus.STUB  # a stub does not block
    # noop, reference and one episode per hack; nothing is played twice
    assert one.episodes == 4
    assert len(seen) == 2 * len(GATES)
    assert report.summary()["explodes"] == {"pass": 1, "fail": 1, "stub": 0}
    assert not report.all_admitted


def test_concurrent_seeds_give_the_same_verdicts() -> None:
    report = _run([1, 2, 3], jobs=3)
    assert [s.admitted for s in report.seed_reports] == [True, False, True]


def test_unknown_gate_names_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown gate"):
        _run([1], ["no_such_gate"])


def test_reports_round_trip_and_render(tmp_path: Path) -> None:
    report = _run([1, 2])
    json_path, md_path = write_reports(report, tmp_path)
    assert json_path.name == "gates-rung1-seeds1-2.json"
    data = json.loads(json_path.read_text())
    assert [s["spec_hash"] for s in data["seed_reports"]] == [
        s.spec_hash for s in report.seed_reports
    ]
    assert load_report(json_path) == report
    markdown = md_path.read_text()
    assert "| gate | seed 1 | seed 2 |" in markdown
    assert "| `explodes` | pass | FAIL |" in markdown
    assert "## Reward hacks" in markdown
    assert "| `secretly_fixes` | known_open (1) | known_open (1) |" in markdown
    assert "Known-open weaknesses" in markdown and "Phase 3" in markdown
    assert "kaboom" in markdown
    summary = render_summary(report)
    assert "1/2 seeds admitted" in summary
    assert "known-open reward hacks (score 1 today): secretly_fixes" in summary
    with pytest.raises(ValueError):
        load_report(tmp_path / "missing.json")


def test_admissions_need_a_complete_report() -> None:
    full = _run([1, 2])
    assert {k: v[0] for k, v in admissions(full).items()} == {(1, 1): True, (1, 2): False}
    subset = _run([1], ["untouched_scores_zero"])
    assert subset.seed_reports[0].admitted and not subset.complete
    assert admissions(subset)[(1, 1)][0] is False
