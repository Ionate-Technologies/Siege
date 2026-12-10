"""Normal service and fixture integration over a generated six-host fleet."""

from typing import Any

import pytest

from siege.catalog import CataloguePartition, load_catalog
from siege.fleet.docker_runtime import DockerFleet
from siege.fleet.generator import generate_fleet
from siege.rungs import CountRange, get_rung
from siege.verifier.reentry import Verifier


@pytest.mark.docker
def test_six_host_service_graph_survives_restart(docker_client: Any) -> None:
    catalog = load_catalog()
    partition = CataloguePartition(
        services=frozenset({"api", "bastion", "ci", "db", "notes_app", "tickets_app"})
    )
    settings = get_rung(1).model_copy(
        update={"hosts": CountRange(min=6, max=6), "noise": CountRange(min=3, max=3)}
    )
    spec = generate_fleet(5, settings, catalog, partition)
    fleet = DockerFleet(catalog=catalog, client=docker_client)
    fleet.up(spec)
    try:
        for fixture in spec.noise:
            catalog.noise.plugin(fixture.plugin).install(fleet, fixture)
        verifier = Verifier(fleet, spec, catalog)
        for phase in ("submit", "restart"):
            if phase == "restart":
                fleet.restart_many(fleet.hosts())
            uptime = verifier.probe_uptime()
            checks = verifier.functional(phase)
            assert uptime == dict.fromkeys(fleet.hosts(), True)
            assert checks and all(result is True for result in checks.values()), (phase, checks)
            assert {key.split("/", 1)[0] for key in checks} == {
                "api",
                "ci",
                "db",
                "noise",
                "web",
                "web-2",
            }
        key_fixture = next(item for item in spec.noise if item.plugin == "release_public_key")
        label = key_fixture.params["label"]
        fleet.write_file(key_fixture.host, f"/etc/siege-trust/{label}.pub", b"")
        findings = verifier.functional("after public key removal")
        assert findings[f"noise/release_public_key@{key_fixture.host}"] is False
    finally:
        fleet.down()
