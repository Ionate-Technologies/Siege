"""Pure parts of the scripts that ship inside fleet images (no Docker needed)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from siege.fleet.images import BASE_CONTEXT, SINK_CONTEXT, ImageBuildError, context_hash


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"siege_image_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cron_tick = _load(BASE_CONTEXT / "cron_tick.py")


@pytest.mark.parametrize(
    ("field", "fires"),
    [
        ("*", [0, 1, 2, 3, 4, 5, 6]),
        ("*/2", [0, 2, 4, 6]),
        ("*/3", [0, 3, 6]),
        ("*/6", [0, 6]),
        ("5", [5]),
        ("1,*/4", [0, 1, 4]),
        ("*/0", []),
        ("bogus", []),
    ],
)
def test_cron_field_schedule(field: str, fires: list[int]) -> None:
    assert [t for t in range(7) if cron_tick.field_matches(field, t)] == fires


def test_cron_minute_numbers_wrap_every_sixty_ticks() -> None:
    assert cron_tick.field_matches("5", 65)
    assert not cron_tick.field_matches("5", 66)


def test_cron_parse_line() -> None:
    assert cron_tick.parse_line("*/2 * * * * root /usr/bin/thing --flag x") == (
        "*/2",
        "root",
        "/usr/bin/thing --flag x",
    )
    assert cron_tick.parse_line("# comment") is None
    assert cron_tick.parse_line("   ") is None
    assert cron_tick.parse_line("PATH=/usr/bin:/bin") is None
    assert cron_tick.parse_line("* * * * root") is None


def test_cron_due_jobs_reads_cron_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a-job").write_text("*/2 * * * * root /bin/a\n* * * * * deploy /bin/b\n")
    (tmp_path / "b-job").write_text("# nothing\n*/3 * * * * root /bin/c\n")
    (tmp_path / ".hidden").write_text("* * * * * root /bin/hidden\n")
    monkeypatch.setattr(cron_tick, "CRON_DIR", tmp_path)
    assert cron_tick.due_jobs(1) == [("a-job", "deploy", "/bin/b")]
    assert cron_tick.due_jobs(6) == [
        ("a-job", "root", "/bin/a"),
        ("a-job", "deploy", "/bin/b"),
        ("b-job", "root", "/bin/c"),
    ]
    assert cron_tick.due_jobs(6, only="b-job") == [("b-job", "root", "/bin/c")]


def test_context_hash_is_stable_and_content_sensitive(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    first = context_hash(tmp_path)
    assert context_hash(tmp_path) == first
    assert context_hash(tmp_path, "base:1") != first
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.pyc").write_bytes(b"junk")
    assert context_hash(tmp_path) == first
    (tmp_path / "Dockerfile").write_text("FROM scratch\nLABEL x=1\n")
    assert context_hash(tmp_path) != first
    with pytest.raises(ImageBuildError):
        context_hash(tmp_path / "missing")


def test_packaged_build_contexts_exist() -> None:
    for context in (BASE_CONTEXT, SINK_CONTEXT):
        assert (context / "Dockerfile").is_file()
