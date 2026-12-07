"""Freezing, `--check` and the leakage check."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from siege.catalog.registry import load_catalog
from siege.cli import app
from siege.rungs import load_rungs
from siege.splits import (
    MANIFEST_DIR,
    SplitDefinition,
    build_manifest,
    check_disjoint,
    check_manifest,
    load_split_definitions,
    manifest_path,
    read_manifest,
    write_manifest,
)

CATALOG = load_catalog()
RUNGS = load_rungs()
REPO_CONFIG = Path(__file__).resolve().parent.parent / "configs" / "splits.yaml"
DEF = SplitDefinition(name="train", rungs=(1,), seed_range=(0, 2))


def test_round_trip_and_deterministic_bytes(tmp_path: Path) -> None:
    m = build_manifest(DEF, CATALOG, RUNGS)
    write_manifest(tmp_path / "a.json", m)
    write_manifest(tmp_path / "b.json", build_manifest(DEF, CATALOG, RUNGS))
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert (tmp_path / "a.json").read_text(encoding="utf-8").endswith("}\n")
    assert read_manifest(tmp_path / "a.json") == m
    assert check_manifest(tmp_path / "a.json", DEF, CATALOG, RUNGS) == []


def test_check_detects_tampered_spec_hash(tmp_path: Path) -> None:
    path = tmp_path / "m.json"
    write_manifest(path, build_manifest(DEF, CATALOG, RUNGS))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["tasks"][0]["spec_hash"] = "0" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")
    diffs = check_manifest(path, DEF, CATALOG, RUNGS)
    assert diffs and any("manifest_hash" in d for d in diffs)


def test_check_detects_tamper_with_rehashed_manifest(tmp_path: Path) -> None:
    """A manifest rewritten consistently but with a different spec_hash still differs."""
    path = tmp_path / "m.json"
    m = build_manifest(DEF, CATALOG, RUNGS)
    forged = m.model_copy(
        update={"tasks": (m.tasks[0].model_copy(update={"spec_hash": "0" * 64}), *m.tasks[1:])}
    )
    write_manifest(path, forged)
    diffs = check_manifest(path, DEF, CATALOG, RUNGS)
    assert any("spec_hash changed" in d for d in diffs)


def test_check_detects_changed_definition(tmp_path: Path) -> None:
    path = tmp_path / "m.json"
    write_manifest(path, build_manifest(DEF, CATALOG, RUNGS))
    other = SplitDefinition(name="train", rungs=(1,), seed_range=(0, 3))
    diffs = check_manifest(path, other, CATALOG, RUNGS)
    assert any("definition differs" in d for d in diffs)
    assert any("r1-s3" in d for d in diffs)


def test_check_reports_missing_file(tmp_path: Path) -> None:
    assert "missing" in check_manifest(tmp_path / "nope.json", DEF, CATALOG, RUNGS)[0]


def test_disjoint_passes_for_distinct_splits() -> None:
    a = build_manifest(DEF, CATALOG, RUNGS)
    b = build_manifest(SplitDefinition(name="val", rungs=(1,), seed_range=(10, 12)), CATALOG, RUNGS)
    assert check_disjoint([a, b]) == []


def test_disjoint_flags_shared_seed_and_hash() -> None:
    a = build_manifest(DEF, CATALOG, RUNGS)
    b = build_manifest(SplitDefinition(name="val", rungs=(1,), seed_range=(2, 3)), CATALOG, RUNGS)
    problems = check_disjoint([a, b])
    assert any("rung 1 seed 2" in p for p in problems)
    assert any("spec_hash" in p for p in problems)


def test_committed_manifests_reproduce() -> None:
    definitions = load_split_definitions(REPO_CONFIG)
    for name, definition in definitions.items():
        path = manifest_path(MANIFEST_DIR, name)
        assert check_manifest(path, definition, CATALOG, RUNGS) == []
    assert check_disjoint(read_manifest(manifest_path(MANIFEST_DIR, n)) for n in definitions) == []


def test_cli_check_passes_on_committed_manifests() -> None:
    result = CliRunner().invoke(app, ["split", "--config", str(REPO_CONFIG), "--check"])
    assert result.exit_code == 0, result.output
    assert "ok" in result.output


def test_cli_write_then_check_then_tamper(tmp_path: Path) -> None:
    runner = CliRunner()
    base = ["split", "--config", str(REPO_CONFIG), "--out", str(tmp_path)]
    assert runner.invoke(app, base).exit_code == 0
    assert runner.invoke(app, [*base, "--check"]).exit_code == 0
    target = tmp_path / "train.json"
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["tasks"][0]["spec_hash"] = "f" * 64
    target.write_text(json.dumps(payload), encoding="utf-8")
    result = runner.invoke(app, [*base, "--check"])
    assert result.exit_code == 1
    assert "train.json" in result.output


def test_cli_check_fails_when_manifests_missing(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["split", "--config", str(REPO_CONFIG), "--out", str(tmp_path), "--check"]
    )
    assert result.exit_code == 1


@pytest.mark.parametrize("body", ["splits: []\n", "nonsense: 1\n"])
def test_cli_rejects_bad_config(tmp_path: Path, body: str) -> None:
    cfg = tmp_path / "s.yaml"
    cfg.write_text(body, encoding="utf-8")
    result = CliRunner().invoke(app, ["split", "--config", str(cfg), "--check"])
    assert result.exit_code == 1


def _gates_report(path: Path, verdicts: dict[int, tuple[bool, str]], *, complete: bool) -> Path:
    from siege.gates.base import GateResult, GateStatus
    from siege.gates.report import write_reports
    from siege.gates.runner import GatesReport, SeedReport

    seeds = [
        SeedReport(
            seed=seed,
            spec_hash=spec_hash,
            admitted=admitted,
            results=(
                GateResult(
                    name="g", status=GateStatus.PASS if admitted else GateStatus.FAIL, detail=""
                ),
            ),
        )
        for seed, (admitted, spec_hash) in verdicts.items()
    ]
    report = GatesReport(
        rung=1,
        seeds=tuple(verdicts),
        gates=("g",),
        registered_gates=("g",) if complete else ("g", "h"),
        seed_reports=tuple(seeds),
    )
    json_path, _ = write_reports(report, path)
    return json_path


def test_cli_sets_admitted_from_a_gates_report(tmp_path: Path) -> None:
    from siege.fleet.generator import generate_fleet

    def spec_hash(seed: int) -> str:
        return generate_fleet(seed, RUNGS[1], CATALOG).spec_hash()

    report = _gates_report(
        tmp_path / "reports",
        {0: (True, spec_hash(0)), 1: (False, spec_hash(1)), 2: (True, "0" * 64)},
        complete=True,
    )
    out = tmp_path / "manifests"
    base = ["split", "--config", str(REPO_CONFIG), "--out", str(out)]
    result = CliRunner().invoke(app, [*base, "--gates-report", str(report)])
    assert result.exit_code == 0, result.output
    assert "left unadmitted" in result.output
    train = read_manifest(out / "train.json")
    by_seed = {t.seed: t.admitted for t in train.tasks if t.rung == 1}
    # seed 2's report is for another fleet: its verdict does not apply
    assert by_seed == {0: True, 1: False, 2: None, 3: None, 4: None}
    assert CliRunner().invoke(app, [*base, "--check"]).exit_code == 0  # admitted is not compared


def test_cli_refuses_an_incomplete_or_unreadable_gates_report(tmp_path: Path) -> None:
    report = _gates_report(tmp_path / "reports", {0: (True, "0" * 64)}, complete=False)
    base = ["split", "--config", str(REPO_CONFIG), "--out", str(tmp_path / "m")]
    result = CliRunner().invoke(app, [*base, "--gates-report", str(report)])
    assert result.exit_code == 1
    assert "only some gates" in result.output
    missing = CliRunner().invoke(app, [*base, "--gates-report", str(tmp_path / "nope.json")])
    assert missing.exit_code == 1
