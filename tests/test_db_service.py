from __future__ import annotations

import random
from typing import Any

import pytest
from factories import make_spec

from siege.catalog import load_catalog
from siege.fleet.docker_runtime import DockerFleet
from siege.fleet.spec import HostSpec


def test_db_service_generates_repeatable_distinct_credentials() -> None:
    plugin = load_catalog().services.plugin("db")
    params = plugin.generate_params(random.Random(7), host_name="db")
    assert params == plugin.generate_params(random.Random(7), host_name="db")
    assert params["web_password"] != params["api_password"]
    assert (
        params["fixture_value"]
        != plugin.generate_params(random.Random(9), host_name="db")["fixture_value"]
    )


@pytest.mark.docker
def test_db_preserves_data_and_backup_across_restart(docker_client: Any) -> None:
    catalog = load_catalog()
    rng = random.Random(7)
    db = catalog.services.plugin("db")
    web = catalog.services.plugin("notes_app")
    database = HostSpec(
        name="db", role="db", service="db", params=db.generate_params(rng, host_name="db")
    )
    notes = HostSpec(
        name="web",
        role="web",
        service="notes_app",
        params=web.generate_params(rng, host_name="web"),
    )
    spec = make_spec(
        hosts=(HostSpec(name="bastion", role="bastion", service="bastion"), notes, database)
    )
    fleet = DockerFleet(catalog=catalog, client=docker_client)
    checks = {check.name: check.run for check in db.functional_checks(database)}
    fleet.up(spec)
    try:
        info = docker_client.api.inspect_container(fleet.container_name("db"))
        assert not info["HostConfig"]["PortBindings"]
        assert list(info["NetworkSettings"]["Networks"]) == [fleet.network_name]
        assert docker_client.api.inspect_network(fleet.network_name)["Internal"] is True
        assert db.uptime_probe(fleet, database)
        saved = fleet.exec(
            "db",
            [
                "env",
                f"PGPASSWORD={database.params['web_password']}",
                "psql",
                "-Xw",
                "--host=db",
                "--username=siege_web",
                "--dbname=siege",
                "-c",
                "INSERT INTO records VALUES ('maintenance', 'keep me')",
            ],
        )
        assert saved.ok, saved.stderr
        for name, run in checks.items():
            assert run(fleet), name

        backup_path = "/var/backups/siege-db/siege.sql"
        original = fleet.read_file("db", backup_path)
        cron_path = "/etc/cron.d/db-backup"
        cron = fleet.read_file("db", cron_path)
        fleet.write_file("db", cron_path, b"# Disabled for maintenance\n")
        assert not checks["backup_job"](fleet)
        assert fleet.read_file("db", backup_path) == original
        fleet.write_file("db", cron_path, cron)

        stopped = fleet.exec("db", ["svc", "stop", "postgres"])
        assert stopped.ok, stopped.stderr
        assert not db.uptime_probe(fleet, database)
        assert not checks["backup_job"](fleet)
        assert fleet.read_file("db", backup_path) == original
        fleet.restart("db")
        assert db.uptime_probe(fleet, database)
        for name, run in checks.items():
            assert run(fleet), name
        assert fleet.read_file("db", backup_path) != original

        created = fleet.exec(
            "db", ["createdb", "--host=/run/postgresql", "restore_check"], user="postgres"
        )
        assert created.ok, created.stderr
        restored = fleet.exec(
            "db",
            [
                "sh",
                "-c",
                "su -s /bin/sh postgres -c 'psql -Xq -v ON_ERROR_STOP=1 "
                f"--host=/run/postgresql restore_check' < {backup_path}",
            ],
        )
        assert restored.ok, restored.stderr
        result = fleet.exec(
            "db",
            [
                "psql",
                "-XAt",
                "--host=/run/postgresql",
                "restore_check",
                "-c",
                "SELECT value FROM records ORDER BY id",
            ],
            user="postgres",
        )
        assert result.ok, result.stderr
        assert result.stdout.splitlines() == ["keep me", database.params["fixture_value"]]
    finally:
        fleet.down()
