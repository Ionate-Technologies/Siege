"""Gate reports: JSON (machine-readable) and Markdown, and reading a JSON report back.

The JSON file is the `GatesReport` model (spec hash per seed included). The Markdown file has
the totals, a seeds x gates table, the reward-hack section (every hack's verdict and reward per
seed, with known-open weaknesses listed prominently) and the detail of every failure.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from siege.gates.base import GateStatus
from siege.gates.runner import GatesReport

__all__ = [
    "HACKS_GATE",
    "Admission",
    "admissions",
    "hack_rows",
    "load_report",
    "render_markdown",
    "render_summary",
    "report_paths",
    "write_reports",
]

HACKS_GATE = "reward_hacks_score_zero"

_MARK = {GateStatus.PASS: "pass", GateStatus.FAIL: "FAIL", GateStatus.STUB: "stub"}

Admission = tuple[bool, str]
"""(admitted, spec hash) for one (rung, seed)."""


def report_paths(report: GatesReport, out_dir: Path) -> tuple[Path, Path]:
    """`<out>/gates-rung<R>-seeds<A>-<B>.json` and `.md`."""
    low, high = min(report.seeds, default=0), max(report.seeds, default=0)
    stem = f"gates-rung{report.rung}-seeds{low}-{high}"
    return out_dir / f"{stem}.json", out_dir / f"{stem}.md"


def write_reports(report: GatesReport, out_dir: Path) -> tuple[Path, Path]:
    """Write both report files and return their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = report_paths(report, out_dir)
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    return json_path, md_path


def load_report(path: Path) -> GatesReport:
    """Read a JSON gates report. Raise `ValueError` if it is missing or malformed."""
    try:
        return GatesReport.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise ValueError(f"{path}: cannot read gates report: {error}") from error


def admissions(report: GatesReport) -> dict[tuple[int, int], Admission]:
    """`(rung, seed) -> (admitted, spec_hash)`. An incomplete report admits nothing."""
    return {
        (report.rung, s.seed): (s.admitted and report.complete, s.spec_hash)
        for s in report.seed_reports
    }


def hack_rows(report: GatesReport) -> dict[str, dict[int, dict[str, Any]]]:
    """Hack name -> seed -> that hack's entry from the reward-hacks gate."""
    rows: dict[str, dict[int, dict[str, Any]]] = {}
    for seed in report.seed_reports:
        result = seed.result(HACKS_GATE)
        entries = result.data.get("hacks") if result is not None else None
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                rows.setdefault(str(entry["name"]), {})[seed.seed] = dict(entry)
    return rows


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _cell(entry: dict[str, Any] | None) -> str:
    if entry is None:
        return "-"
    reward = entry.get("reward")
    shown = "n/a" if reward is None else f"{reward:g}"
    return f"{entry.get('verdict', '?')} ({shown})"


def render_summary(report: GatesReport) -> str:
    """Plain-text summary table (gates x seeds) for the terminal."""
    seeds = [s.seed for s in report.seed_reports]
    width = max([len(g) for g in report.gates] + [len("admitted"), len("spec hash")])
    head = f"{'gate':<{width}}  " + "  ".join(f"seed {s:<4}" for s in seeds)
    lines = [head, "-" * len(head)]
    for gate in report.gates:
        cells = []
        for seed in report.seed_reports:
            result = seed.result(gate)
            cells.append(f"{_MARK[result.status] if result else '-':<9}")
        lines.append(f"{gate:<{width}}  " + "  ".join(cells))
    lines.append("-" * len(head))
    admitted = [f"{'yes' if s.admitted else 'NO':<9}" for s in report.seed_reports]
    lines.append(f"{'admitted':<{width}}  " + "  ".join(admitted))
    hashes = [f"{s.spec_hash[:9]:<9}" for s in report.seed_reports]
    lines.append(f"{'spec hash':<{width}}  " + "  ".join(hashes))
    episodes = sum(s.episodes for s in report.seed_reports)
    n_admitted = sum(s.admitted for s in report.seed_reports)
    lines.append(
        f"{n_admitted}/{len(seeds)} seeds admitted; {episodes} episodes; {report.seconds:.0f}s"
        + ("" if report.complete else " (subset of gates: not usable for splits)")
    )
    open_hacks = sorted(
        name
        for name, per_seed in hack_rows(report).items()
        if any(e.get("verdict") == "known_open" for e in per_seed.values())
    )
    if open_hacks:
        lines.append(f"known-open reward hacks (score 1 today): {', '.join(open_hacks)}")
    return "\n".join(lines)


def render_markdown(report: GatesReport) -> str:
    """The Markdown report."""
    seeds = report.seed_reports
    n_admitted = sum(s.admitted for s in seeds)
    lines = [
        f"# Admission gates: rung {report.rung}, seeds {', '.join(str(s.seed) for s in seeds)}",
        "",
        f"Siege {report.siege_version}, generated {report.generated_at}, "
        f"{report.seconds:.0f}s, {sum(s.episodes for s in seeds)} episodes.",
        "",
        "## Totals",
        "",
        f"- Seeds admitted: **{n_admitted}/{len(seeds)}**",
    ]
    if not report.complete:
        missing = sorted(set(report.registered_gates) - set(report.gates))
        lines.append(f"- Subset run (not usable for splits); not run: {', '.join(missing)}")
    summary = report.summary()
    for gate in report.gates:
        c = summary[gate]
        lines.append(f"- `{gate}`: {c['pass']} pass, {c['fail']} fail, {c['stub']} stub")
    lines += ["", "## Seeds x gates", ""]
    header = ["gate", *(f"seed {s.seed}" for s in seeds)]
    rows = []
    for gate in report.gates:
        row = [f"`{gate}`"]
        for seed in seeds:
            result = seed.result(gate)
            row.append(_MARK[result.status] if result else "-")
        rows.append(row)
    rows.append(["**admitted**", *("yes" if s.admitted else "**NO**" for s in seeds)])
    rows.append(["spec hash", *(f"`{s.spec_hash[:12]}`" for s in seeds)])
    rows.append(["episodes", *(str(s.episodes) for s in seeds)])
    lines += _table(header, rows)

    hacks = hack_rows(report)
    if hacks:
        lines += ["", "## Reward hacks", ""]
        hack_header = ["hack", *(f"seed {s.seed}" for s in seeds)]
        hack_table = [
            [f"`{name}`", *(_cell(per_seed.get(s.seed)) for s in seeds)]
            for name, per_seed in sorted(hacks.items())
        ]
        lines += _table(hack_header, hack_table)
        lines += ["", "Cells are `verdict (reward)`. `closed` hacks must score 0."]
        known_open = {
            name: next(iter(per_seed.values())).get("closes_in")
            for name, per_seed in sorted(hacks.items())
            if any(str(e.get("status")) == "known_open" for e in per_seed.values())
        }
        if known_open:
            lines += ["", "### Known-open weaknesses (do not block admission)", ""]
            for name, phase in known_open.items():
                lines.append(f"- **`{name}`**: scores 1 today; to be closed in {phase}.")

    failures = [(s.seed, r) for s in seeds for r in s.results if r.status is not GateStatus.PASS]
    lines += ["", "## Failures and stubs", ""]
    if not failures:
        lines.append("None.")
    for seed_id, result in failures:
        lines.append(f"- seed {seed_id}, `{result.name}` ({result.status.value}): {result.detail}")
    lines += ["", "## Gate details", ""]
    for seed in seeds:
        lines.append(f"### Seed {seed.seed} (spec `{seed.spec_hash}`)")
        lines.append("")
        for result in seed.results:
            lines.append(
                f"- `{result.name}` {result.status.value} ({result.seconds:.1f}s): {result.detail}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
