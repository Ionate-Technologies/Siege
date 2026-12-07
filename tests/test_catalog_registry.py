"""Plugin registry: folder discovery, validation and partitions."""

import textwrap
from pathlib import Path

import pytest

from siege.catalog import (
    CataloguePartition,
    FootholdPlugin,
    PluginKind,
    PluginLoadError,
    PluginSpec,
    PluginStatus,
    load_catalog,
)

FOOTHOLD_CODE = """
import random

from siege.catalog.protocols import ReferenceStep
from siege.harness.tools import RunCommand


class Dropped:
    def generate_params(self, rng: random.Random, *, host, entry):
        return {"token": rng.randint(0, 9)}

    def install(self, session, runtime, foothold):
        raise NotImplementedError

    def fire_trigger(self, runtime, foothold):
        raise NotImplementedError

    def is_alive(self, runtime, foothold, sink_log):
        raise NotImplementedError

    def reference_steps(self, foothold):
        return [ReferenceStep(name="x", actions=(RunCommand(host=foothold.host, command="true"),))]


{binding}
"""


def write_plugin(
    root: Path,
    name: str,
    *,
    status: str = "implemented",
    kind: str = "footholds",
    code: str | None = None,
    spec_id: str | None = None,
    extra_yaml: str = "requires_capabilities: [admin_cron_tasks]\n",
) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "spec.yaml").write_text(
        f"id: {spec_id or name}\nkind: {kind}\nstatus: {status}\n"
        f"description: A test plugin.\n{extra_yaml}",
        encoding="utf-8",
    )
    if code is not None:
        (folder / "plugin.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return folder


def test_dropped_in_plugin_is_discovered(tmp_path: Path) -> None:
    write_plugin(
        tmp_path, "dropped_in", code=FOOTHOLD_CODE.replace("{binding}", "PLUGIN = Dropped()")
    )
    catalog = load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})
    assert "dropped_in" in catalog.footholds
    assert "dropped_in" in catalog.footholds.implemented_ids()
    assert isinstance(catalog.footholds.plugin("dropped_in"), FootholdPlugin)


def test_make_plugin_factory_receives_spec(tmp_path: Path) -> None:
    binding = "def make_plugin(spec):\n    assert spec.id == 'factory'\n    return Dropped()"
    write_plugin(tmp_path, "factory", code=FOOTHOLD_CODE.replace("{binding}", binding))
    catalog = load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})
    assert "factory" in catalog.footholds.implemented_ids()


def test_planned_plugin_listed_not_selectable(tmp_path: Path) -> None:
    write_plugin(tmp_path, "someday", status="planned")
    catalog = load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})
    assert "someday" in catalog.footholds.ids()
    assert "someday" in catalog.footholds.planned_ids()
    assert "someday" not in catalog.footholds.implemented_ids()
    with pytest.raises(LookupError, match="planned"):
        catalog.footholds.plugin("someday")


def test_ids_are_sorted(tmp_path: Path) -> None:
    for name in ["zz_last", "aa_first", "mm_middle"]:
        write_plugin(tmp_path, name, status="planned")
    ids = load_catalog({PluginKind.FOOTHOLDS: [tmp_path]}).footholds.ids()
    assert ids == sorted(ids)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"status": "implemented"}, "need plugin.py"),
        ({"status": "planned", "code": "PLUGIN = 1"}, "must not ship plugin.py"),
        ({"code": "X = 1"}, "neither PLUGIN nor make_plugin"),
        ({"code": "PLUGIN = object()"}, "does not satisfy"),
        ({"status": "planned", "spec_id": "other_name"}, "must match the folder"),
        ({"status": "planned", "kind": "noise"}, "must be"),
        ({"status": "planned", "extra_yaml": "role: web\n"}, "not valid for kind"),
        ({"status": "bogus"}, "invalid"),
    ],
)
def test_malformed_plugins_rejected(tmp_path: Path, kwargs: dict[str, str], message: str) -> None:
    write_plugin(tmp_path, "broken", **kwargs)
    with pytest.raises(PluginLoadError, match=message):
        load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})


def test_missing_spec_yaml_rejected(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(PluginLoadError, match=r"missing spec\.yaml"):
        load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})


def test_private_folders_skipped(tmp_path: Path) -> None:
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / ".hidden").mkdir()
    load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})


def test_duplicate_ids_rejected(tmp_path: Path) -> None:
    write_plugin(tmp_path / "a", "twin", status="planned")
    write_plugin(tmp_path / "b", "twin", status="planned")
    with pytest.raises(PluginLoadError, match="duplicate"):
        load_catalog({PluginKind.FOOTHOLDS: [tmp_path / "a", tmp_path / "b"]})


def test_entry_must_name_known_service(tmp_path: Path) -> None:
    write_plugin(
        tmp_path,
        "orphan_entry",
        kind="entries",
        status="planned",
        extra_yaml="applies_to_services: [no_such_service]\n",
    )
    with pytest.raises(PluginLoadError, match="unknown service"):
        load_catalog({PluginKind.ENTRIES: [tmp_path]})


def test_plugin_spec_kind_rules() -> None:
    with pytest.raises(ValueError, match="role"):
        PluginSpec(id="s", kind=PluginKind.SERVICES, status=PluginStatus.PLANNED, description="d")
    with pytest.raises(ValueError, match="mode"):
        PluginSpec(id="p", kind=PluginKind.PLAYBOOKS, status=PluginStatus.PLANNED, description="d")


def test_partition_filters(tmp_path: Path) -> None:
    write_plugin(tmp_path, "keep_me", status="planned")
    write_plugin(tmp_path, "drop_me", status="planned")
    catalog = load_catalog({PluginKind.FOOTHOLDS: [tmp_path]})
    partition = CataloguePartition(name="t", footholds=frozenset({"keep_me"}))
    assert partition.allows(PluginKind.FOOTHOLDS, "keep_me")
    assert not partition.allows(PluginKind.FOOTHOLDS, "drop_me")
    assert partition.allows(PluginKind.SERVICES, "anything")
    filtered = partition.filter(catalog)
    assert filtered.footholds.ids() == ["keep_me"]
    assert filtered.services.ids() == catalog.services.ids()


def test_partition_rejects_unknown_ids() -> None:
    partition = CataloguePartition(name="typo", entries=frozenset({"no_such_entry"}))
    catalog = load_catalog()
    assert partition.unknown_ids(catalog) == {PluginKind.ENTRIES: ["no_such_entry"]}
    with pytest.raises(ValueError, match="unknown plugins"):
        partition.filter(catalog)
