"""`siege split`: generate, gate and freeze task-set manifests."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Annotated

import typer

from siege.catalog.registry import load_catalog
from siege.gates.report import admissions, load_report
from siege.rungs import load_rungs
from siege.splits import (
    MANIFEST_DIR,
    apply_admissions,
    build_manifest,
    check_disjoint,
    check_manifest,
    load_split_definitions,
    manifest_path,
    read_manifest,
    write_manifest,
)


def command(
    config: Annotated[Path, typer.Option(help="Split config, e.g. configs/splits.yaml.")] = Path(
        "configs/splits.yaml"
    ),
    out: Annotated[Path, typer.Option(help="Directory for the manifests.")] = MANIFEST_DIR,
    check: Annotated[
        bool, typer.Option("--check", help="Verify existing manifests instead of writing.")
    ] = False,
    gates_report: Annotated[
        list[Path] | None,
        typer.Option(
            "--gates-report",
            help="JSON report from `siege gates`; sets each task's admitted flag (repeatable).",
        ),
    ] = None,
) -> None:
    """Build the train, val, held-out standard and hard manifests.

    With `--gates-report`, each task covered by a report gets `admitted` from it, provided the
    report ran every gate and was made for the same fleet (same spec hash). Tasks no report
    covers stay unadmitted (`null`). `--check` ignores `admitted`.
    """
    verdicts: dict[tuple[int, int], tuple[bool, str]] = {}
    for path in gates_report or []:
        try:
            report = load_report(path)
        except ValueError as error:
            typer.echo(f"siege split: {error}", err=True)
            raise typer.Exit(code=1) from error
        if not report.complete:
            typer.echo(f"siege split: {path} ran only some gates; it cannot admit tasks", err=True)
            raise typer.Exit(code=1)
        verdicts.update(admissions(report))
    try:
        definitions = load_split_definitions(config)
    except (OSError, ValueError) as error:
        typer.echo(f"siege split: {error}", err=True)
        raise typer.Exit(code=1) from error
    catalog = load_catalog()
    rungs = load_rungs()

    if check:
        problems: list[str] = []
        manifests = []
        for name, definition in definitions.items():
            path = manifest_path(out, name)
            problems += check_manifest(path, definition, catalog, rungs)
            with contextlib.suppress(ValueError):  # already reported by check_manifest
                manifests.append(read_manifest(path))
        problems += check_disjoint(manifests)
        if problems:
            typer.echo("siege split --check: FAILED", err=True)
            for problem in problems:
                typer.echo(f"  - {problem}", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"siege split --check: ok ({len(definitions)} manifests reproduce, disjoint)")
        return

    built = {n: build_manifest(d, catalog, rungs) for n, d in definitions.items()}
    problems = check_disjoint(built.values())
    if problems:
        typer.echo("siege split: splits are not disjoint", err=True)
        for problem in problems:
            typer.echo(f"  - {problem}", err=True)
        raise typer.Exit(code=1)
    if verdicts:
        for name in list(built):
            built[name], mismatches = apply_admissions(built[name], verdicts)
            for mismatch in mismatches:
                typer.echo(f"siege split: warning: {mismatch}", err=True)
    for name, manifest in built.items():
        path = manifest_path(out, name)
        write_manifest(path, manifest)
        typer.echo(
            f"{path}: {len(manifest.tasks)} tasks "
            f"({sum(t.admitted is True for t in manifest.tasks)} admitted), "
            f"{len(manifest.skipped)} skipped, "
            f"hash {manifest.manifest_hash()[:12]}"
        )
