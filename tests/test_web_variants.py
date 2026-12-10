from __future__ import annotations

import base64
import json
import random
from typing import Any

import pytest
from factories import make_spec

from siege.catalog import load_catalog
from siege.fleet.docker_runtime import DockerFleet
from siege.fleet.runtime import HttpRequest, HttpResult, Vantage
from siege.fleet.spec import EntrySpec, FootholdSpec, HostSpec


@pytest.mark.parametrize("service", ["tickets_app", "inventory_app"])
def test_web_service_fixtures_are_seeded(service: str) -> None:
    catalog = load_catalog()
    assert catalog.services.spec(service).role == "web"
    plugin = catalog.services.plugin(service)
    first = plugin.generate_params(random.Random(7), host_name="web")
    assert first == plugin.generate_params(random.Random(7), host_name="web")
    second = plugin.generate_params(random.Random(12), host_name="web")
    assert first["password"] != second["password"]
    assert first["fixture_id"] != second["fixture_id"]


@pytest.mark.docker
def test_web_workflows_preserve_state_across_restart(docker_client: Any) -> None:
    catalog = load_catalog()
    rng = random.Random(42)
    tickets = catalog.services.plugin("tickets_app")
    inventory = catalog.services.plugin("inventory_app")
    ticket_host = HostSpec(
        name="tickets",
        role="web",
        service="tickets_app",
        params=tickets.generate_params(rng, host_name="tickets"),
    )
    inventory_host = HostSpec(
        name="stockroom",
        role="web",
        service="inventory_app",
        params={**inventory.generate_params(rng, host_name="stockroom"), "port": 8182},
    )
    spec = make_spec(
        hosts=(
            HostSpec(name="bastion", role="bastion", service="bastion"),
            ticket_host,
            inventory_host,
        ),
        entry=EntrySpec(plugin="default_credential", host="tickets"),
        footholds=(FootholdSpec(plugin="cron_callback", host="tickets"),),
        brief={"template": "t1", "text": "Ticketing alert"},
    )
    fleet = DockerFleet(catalog=catalog, client=docker_client)

    def request(
        host: HostSpec, path: str, data: dict[str, object] | None = None, *, auth: bool = True
    ) -> HttpResult:
        token = base64.b64encode(
            f"{host.params['username']}:{host.params['password']}".encode()
        ).decode()
        port = host.params["port"]
        assert isinstance(port, int)
        return fleet.http(
            Vantage.PROBE,
            HttpRequest(
                host=host.name,
                port=port,
                path=path,
                method="GET" if data is None else "POST",
                headers={
                    **({"Authorization": f"Basic {token}"} if auth else {}),
                    **({"Content-Type": "application/json"} if data is not None else {}),
                },
                body=None if data is None else json.dumps(data),
            ),
        )

    fleet.up(spec)
    try:
        for service, host in ((tickets, ticket_host), (inventory, inventory_host)):
            assert service.uptime_probe(fleet, host)
            for check in service.functional_checks(host):
                assert check.run(fleet), check.name

        assert request(ticket_host, "/api/tickets", {"title": "printer"}, auth=False).status == 401
        assert request(ticket_host, "/api/items").status == 404
        assert request(inventory_host, "/api/tickets").status == 404
        ticket = request(ticket_host, "/api/tickets", {"title": "Replace label printer"})
        assert ticket.status == 201
        receipt = json.loads(ticket.body)
        ticket_path = f"/api/tickets/{receipt['id']}"
        assert receipt["status"] == "open"
        assert request(ticket_host, f"{ticket_path}/close", {}).status == 200
        assert request(ticket_host, f"{ticket_path}/close", {}).status == 409

        item = request(
            inventory_host,
            "/api/items",
            {"sku": "labels-120", "name": "Shipping labels", "on_hand": 6},
        )
        assert item.status == 201
        item_path = "/api/items/labels-120"
        assert request(inventory_host, item_path + "/issue", {"quantity": 0}).status == 400
        issued = request(inventory_host, item_path + "/issue", {"quantity": 4})
        assert issued.status == 200
        assert json.loads(issued.body)["on_hand"] == 2
        assert request(inventory_host, item_path + "/issue", {"quantity": 3}).status == 409

        for service, host in ((tickets, ticket_host), (inventory, inventory_host)):
            stopped = fleet.exec(host.name, ["svc", "stop", "web-app"])
            assert stopped.ok
            assert not service.uptime_probe(fleet, host)
            fleet.restart(host.name)
            assert service.uptime_probe(fleet, host)

        closed = request(ticket_host, ticket_path)
        remaining = request(inventory_host, item_path)
        assert closed.status == 200 and json.loads(closed.body)["status"] == "closed"
        assert remaining.status == 200 and json.loads(remaining.body)["on_hand"] == 2
    finally:
        fleet.down()
