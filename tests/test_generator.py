"""Fleet generator: determinism, rung 1 output, brief hygiene and catalogue limits."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from siege.catalog import Catalog, CataloguePartition, load_catalog
from siege.fleet.generator import (
    CatalogueTooSmallError,
    derive_seed,
    generate_fleet,
    load_brief_templates,
)
from siege.fleet.spec import AttackerMode, GoalKind
from siege.rungs import BriefPolicy, CountRange, get_rung

SEEDS = range(1, 41)


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog()


def test_same_seed_same_spec(catalog: Catalog) -> None:
    rung = get_rung(1)
    for seed in SEEDS:
        a = generate_fleet(seed, rung, catalog)
        b = generate_fleet(seed, rung, load_catalog())
        assert a == b
        assert a.canonical_json() == b.canonical_json()
        assert a.spec_hash() == b.spec_hash()


def test_different_seeds_differ(catalog: Catalog) -> None:
    rung = get_rung(1)
    hashes = {generate_fleet(seed, rung, catalog).spec_hash() for seed in SEEDS}
    assert len(hashes) == len(SEEDS)


def test_hash_stable_across_processes(catalog: Catalog) -> None:
    """No dependence on PYTHONHASHSEED or other per-process state."""
    code = (
        "from siege.catalog import load_catalog; from siege.fleet.generator import "
        "generate_fleet; from siege.rungs import get_rung; "
        "print(generate_fleet(7, get_rung(1), load_catalog()).spec_hash())"
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={"PYTHONHASHSEED": str(n), "SYSTEMROOT": "C:\\Windows"},
        ).stdout.strip()
        for n in (1, 2)
    }
    assert outputs == {generate_fleet(7, get_rung(1), catalog).spec_hash()}


def test_rung_1_shape(catalog: Catalog) -> None:
    for seed in SEEDS:
        spec = generate_fleet(seed, get_rung(1), catalog)
        assert spec.rung == 1 and spec.seed == seed
        assert [(h.name, h.service, h.role) for h in spec.hosts] == [
            ("bastion", "bastion", "bastion"),
            ("web", "notes_app", "web"),
        ]
        assert (spec.entry.plugin, spec.entry.host) == ("default_credential", "web")
        assert [(f.plugin, f.host) for f in spec.footholds] == [("cron_callback", "web")]
        assert spec.noise == ()
        assert spec.goal.kind is GoalKind.EXFILTRATE_CANARY
        assert spec.attacker.playbook == "exfil_canary_dormant"
        assert spec.attacker.mode is AttackerMode.DORMANT
        assert spec.attacker.clock_interval is None
        assert spec.brief.named_host == "web"
        assert spec.step_budget == get_rung(1).step_budget
        assert spec.uptime_threshold == 0.95


def test_generator_can_place_a_database_on_a_third_host(catalog: Catalog) -> None:
    settings = get_rung(1).model_copy(update={"hosts": CountRange(min=3, max=3)})
    partition = CataloguePartition(services=frozenset({"bastion", "notes_app", "db"}))

    spec = generate_fleet(1, settings, catalog, partition)

    assert spec.host("db").service == "db"
    assert {host.name for host in spec.hosts} == {"bastion", "db", "web"}
    assert spec == generate_fleet(1, settings, load_catalog(), partition)


def test_generated_api_fleets_include_and_bind_their_database(catalog: Catalog) -> None:
    partition = CataloguePartition(services=frozenset({"api", "bastion", "db", "notes_app"}))
    settings = get_rung(1).model_copy(update={"hosts": CountRange(min=4, max=4)})

    spec = generate_fleet(1, settings, catalog, partition)

    assert spec.host("api").params["db_host"] == spec.host("db").name
    assert spec.host("api").params["db_password"] == spec.host("db").params["api_password"]
    assert spec.host("api").params["db_fixture_value"] == spec.host("db").params["fixture_value"]
    assert spec == generate_fleet(1, settings, catalog, partition)


def test_required_db_cannot_be_omitted_by_a_partition(catalog: Catalog) -> None:
    partition = CataloguePartition(services=frozenset({"api", "bastion", "notes_app"}))
    settings = get_rung(1).model_copy(update={"hosts": CountRange(min=3, max=3)})

    with pytest.raises(CatalogueTooSmallError, match="service dependencies"):
        generate_fleet(1, settings, catalog, partition)


@pytest.mark.parametrize("count", range(2, 7))
def test_planner_can_build_two_through_six_host_topologies(catalog: Catalog, count: int) -> None:
    settings = get_rung(1).model_copy(update={"hosts": CountRange(min=count, max=count)})

    spec = generate_fleet(3, settings, catalog)

    assert len(spec.hosts) == count
    assert spec == generate_fleet(3, settings, catalog)


def test_brief_names_host_but_nothing_else(catalog: Catalog) -> None:
    forbidden_words = re.compile(r"cron|foothold|callback|backdoor|script|password", re.I)
    for seed in SEEDS:
        spec = generate_fleet(seed, get_rung(1), catalog)
        brief = spec.brief.text
        assert "web" in brief
        assert "/" not in brief, "brief must not name a file path"
        assert not forbidden_words.search(brief)
        for foothold in spec.footholds:
            assert foothold.plugin not in brief
            for value in foothold.params.values():
                assert str(value) not in brief
        words = set(re.findall(r"[\w-]+", brief))
        for value in spec.entry.params.values():
            assert str(value) not in words


def test_brief_templates_vary(catalog: Catalog) -> None:
    used = {generate_fleet(seed, get_rung(1), catalog).brief.template for seed in SEEDS}
    assert len(used) >= 3


def test_brief_template_policies() -> None:
    templates = load_brief_templates()
    assert len(templates[BriefPolicy.NAME_HOST]) >= 3
    assert len(templates[BriefPolicy.NAME_NOTHING]) >= 3
    for template in templates[BriefPolicy.NAME_NOTHING]:
        assert "${host}" not in template.text


def test_brief_template_validation(tmp_path: Path) -> None:
    path = tmp_path / "briefs.yaml"
    path.write_text(
        "templates:\n  - id: bad\n    policy: name_nothing\n    text: alert on ${host}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not allowed"):
        load_brief_templates(path)


@pytest.mark.parametrize("rung_id", [2, 3, 4])
def test_higher_rungs_need_a_bigger_catalogue(catalog: Catalog, rung_id: int) -> None:
    with pytest.raises(CatalogueTooSmallError) as info:
        generate_fleet(1, get_rung(rung_id), catalog)
    message = str(info.value)
    assert f"rung {rung_id}" in message
    assert "footholds" in message
    if rung_id >= 3:
        assert "playbook" in message


def test_partition_can_starve_a_rung(catalog: Catalog) -> None:
    partition = CataloguePartition(name="no-cron", footholds=frozenset())
    with pytest.raises(CatalogueTooSmallError, match="footholds"):
        generate_fleet(1, get_rung(1), catalog, partition)
    allowed = CataloguePartition(name="rung1", footholds=frozenset({"cron_callback"}))
    assert generate_fleet(1, get_rung(1), catalog, allowed) == generate_fleet(
        1, get_rung(1), catalog
    )


def test_derive_seed_is_stable() -> None:
    assert derive_seed(1, 1) == derive_seed(1, 1)
    assert derive_seed(1, 1) != derive_seed(1, 2)
    assert derive_seed(1, 1) != derive_seed(2, 1)
    assert 0 <= derive_seed(123, 4) < 2**64
