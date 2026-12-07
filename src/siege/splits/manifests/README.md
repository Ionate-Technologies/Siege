# Frozen manifests (placeholders)

These manifests are generated from the placeholder `configs/splits.yaml` and are NOT the real
benchmark splits. They exist so the freeze, `siege split --check` and leakage machinery can be
exercised. Real manifests, with admission-gate verdicts, are frozen in Phase 3.

Only rung 1 can be generated today; other tasks are listed under `skipped` with the reason.

Regenerate with `uv run siege split --out src/siege/splits/manifests` and verify with
`uv run siege split --check`.
