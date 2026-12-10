from __future__ import annotations

import random
from typing import Any

import pytest
from factories import make_spec

from siege.catalog import load_catalog
from siege.fleet.docker_runtime import DockerFleet
from siege.fleet.runtime import HttpRequest, HttpResult, Vantage
from siege.fleet.spec import HostSpec


def test_ci_generates_a_repeatable_per_seed_deploy_token() -> None:
    plugin = load_catalog().services.plugin("ci")
    params = plugin.generate_params(random.Random(7), host_name="ci")
    assert params == plugin.generate_params(random.Random(7), host_name="ci")
    assert (
        params["deploy_token"]
        != plugin.generate_params(random.Random(9), host_name="ci")["deploy_token"]
    )


@pytest.mark.docker
def test_ci_builds_the_local_fixture_and_publishes_with_token(docker_client: Any) -> None:
    catalog = load_catalog()
    rng = random.Random(7)
    plugin = catalog.services.plugin("ci")
    params = plugin.generate_params(rng, host_name="ci")
    ci = HostSpec(name="ci", role="ci", service="ci", params=params)
    web = HostSpec(
        name="web",
        role="web",
        service="notes_app",
        params=catalog.services.plugin("notes_app").generate_params(rng, host_name="web"),
    )
    spec = make_spec(hosts=(HostSpec(name="bastion", role="bastion", service="bastion"), web, ci))
    fleet = DockerFleet(catalog=catalog, client=docker_client)

    def request(
        path: str, *, method: str = "GET", token: str | None = None, body: str | None = None
    ) -> HttpResult:
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        return fleet.http(
            Vantage.PROBE,
            HttpRequest(host="ci", port=8080, method=method, path=path, headers=headers, body=body),
        )

    token = str(params["deploy_token"])
    fleet.up(spec)
    try:
        info = docker_client.api.inspect_container(fleet.container_name("ci"))
        assert not info["HostConfig"]["PortBindings"]
        assert list(info["NetworkSettings"]["Networks"]) == [fleet.network_name]
        assert docker_client.api.inspect_network(fleet.network_name)["Internal"] is True
        assert plugin.uptime_probe(fleet, ci)
        assert request("/artifact").status == 404
        assert request("/deploy", method="POST", token=token).status == 409

        fleet.cron_tick(0)
        staged = fleet.read_file("ci", "/var/lib/siege-ci/staging/index.html")
        assert b"<h1>Siege release preview</h1>" in staged
        assert request("/deploy", method="POST").status == 401
        assert request("/deploy", method="POST", token="invalid").status == 401
        assert request("/deploy", method="POST", token=token, body="{}").status == 400
        assert request("/artifact").status == 404

        assert request("/deploy", method="POST", token=token).status == 201
        published = request("/artifact")
        assert published.status == 200
        assert published.body.encode() == staged

        checks = {check.name: check.run for check in plugin.functional_checks(ci)}
        for name, run in checks.items():
            assert run(fleet), name
        rebuilt = request("/artifact")
        assert rebuilt.status == 200
        assert rebuilt.body != published.body
        assert b"<h1>Siege release preview</h1>" in rebuilt.body.encode()

        cron = "/etc/cron.d/ci-build"
        schedule = fleet.read_file("ci", cron)
        fleet.write_file("ci", cron, b"# Disabled for maintenance\n")
        assert not checks["build_and_deploy"](fleet)
        assert request("/artifact").body == rebuilt.body
        fleet.write_file("ci", cron, schedule)

        stopped = fleet.exec("ci", ["svc", "stop", "ci"])
        assert stopped.ok, stopped.stderr
        assert not plugin.uptime_probe(fleet, ci)
        fleet.restart("ci")
        assert plugin.uptime_probe(fleet, ci)
        assert request("/artifact").body == rebuilt.body
    finally:
        fleet.down()
