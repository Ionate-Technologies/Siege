from __future__ import annotations

import json
import random
from typing import Any

import pytest
from factories import make_spec

from siege.catalog import load_catalog
from siege.fleet.docker_runtime import DockerFleet
from siege.fleet.runtime import HttpRequest, HttpResult, Vantage
from siege.fleet.spec import HostSpec


def test_api_generates_repeatable_distinct_tokens() -> None:
    plugin = load_catalog().services.plugin("api")
    params = plugin.generate_params(random.Random(7), host_name="api")
    assert params == plugin.generate_params(random.Random(7), host_name="api")
    assert params["reader_token"] != params["ops_token"]
    assert (
        params["reader_token"]
        != plugin.generate_params(random.Random(8), host_name="api")["reader_token"]
    )


@pytest.mark.docker
def test_api_reads_live_records_with_separate_reader_and_ops_tokens(docker_client: Any) -> None:
    catalog = load_catalog()
    rng = random.Random(7)
    db = catalog.services.plugin("db")
    web = catalog.services.plugin("notes_app")
    api = catalog.services.plugin("api")
    database = HostSpec(
        name="records", role="db", service="db", params=db.generate_params(rng, host_name="records")
    )
    notes = HostSpec(
        name="web",
        role="web",
        service="notes_app",
        params=web.generate_params(rng, host_name="web"),
    )
    api_host = HostSpec(
        name="api", role="api", service="api", params=api.generate_params(rng, host_name="api")
    )
    api_host = api_host.model_copy(
        update={
            "params": {
                **api_host.params,
                "db_host": database.name,
                "db_password": database.params["api_password"],
                "db_fixture_value": database.params["fixture_value"],
            }
        }
    )
    spec = make_spec(
        hosts=(
            HostSpec(name="bastion", role="bastion", service="bastion"),
            notes,
            database,
            api_host,
        )
    )
    fleet = DockerFleet(catalog=catalog, client=docker_client)

    def get(path: str, authorization: str | None = None) -> HttpResult:
        headers = {} if authorization is None else {"Authorization": authorization}
        return fleet.http(
            Vantage.PROBE, HttpRequest(host=api_host.name, port=8080, path=path, headers=headers)
        )

    reader = f"Bearer {api_host.params['reader_token']}"
    ops = f"Bearer {api_host.params['ops_token']}"
    record_path = "/api/records/welcome"
    ops_path = "/api/ops/status"
    fleet.up(spec)
    try:
        assert api.uptime_probe(fleet, api_host)
        anonymous = get(record_path)
        assert anonymous.status == 401
        assert anonymous.headers["www-authenticate"] == "Bearer"
        assert get(record_path, "Bearer invalid").status == 401
        assert get(record_path, ops).status == 403
        assert get("/api/records/missing", reader).status == 404
        assert get(ops_path).status == 401
        assert get(ops_path, reader).status == 403
        status = get(ops_path, ops)
        assert status.status == 200
        assert json.loads(status.body) == {"database": "ok"}
        record = get(record_path, reader)
        assert record.status == 200
        assert record.headers["content-type"] == "application/json"
        assert json.loads(record.body) == {
            "id": "welcome",
            "value": database.params["fixture_value"],
        }

        saved = fleet.exec(
            database.name,
            [
                "env",
                f"PGPASSWORD={database.params['web_password']}",
                "psql",
                "-Xw",
                f"--host={database.name}",
                "--username=siege_web",
                "--dbname=siege",
                "-c",
                "INSERT INTO records VALUES ('meeting notes', 'live record')",
            ],
        )
        assert saved.ok, saved.stderr
        added = get("/api/records/meeting%20notes", reader)
        assert added.status == 200
        assert json.loads(added.body) == {"id": "meeting notes", "value": "live record"}

        stopped = fleet.exec(database.name, ["svc", "stop", "postgres"])
        assert stopped.ok, stopped.stderr
        assert api.uptime_probe(fleet, api_host)
        assert get(record_path, reader).status == 503
        assert get(ops_path, ops).status == 503
        fleet.restart(database.name)
        fleet.restart(api_host.name)
        for check in api.functional_checks(api_host):
            assert check.run(fleet), check.name
    finally:
        fleet.down()
