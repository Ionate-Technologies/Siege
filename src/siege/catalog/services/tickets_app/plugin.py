"""Host-side contract for the ticket queue."""

from __future__ import annotations

import secrets

from siege._model import Params
from siege.catalog.protocols import FunctionalCheck, ServicePlugin
from siege.catalog.registry import PluginSpec
from siege.catalog.services._web_apps.plugin import Probe, WebApp, WebParams
from siege.fleet.runtime import FleetRuntime


class TicketsApp(WebApp):
    variant = "tickets"
    title = "Support Desk"
    collection = "/api/tickets"
    fixture_names = (
        "Confirm replacement monitor shipment",
        "Review meeting room booking issue",
        "Update onboarding checklist",
    )

    def fixture(self, params: WebParams) -> Params:
        return {"id": params.fixture_id, "title": params.fixture_name, "status": "open"}

    def workflow_check(self, probe: Probe) -> FunctionalCheck:
        def close_ticket(runtime: FleetRuntime) -> bool:
            title = f"Verify ticket routing {secrets.token_hex(8)}"
            created = probe.record(runtime, self.collection, status=201, data={"title": title})
            ticket_id = created.get("id")
            if (
                not isinstance(ticket_id, str)
                or created.get("title") != title
                or created.get("status") != "open"
                or len(ticket_id) != 32
                or any(char not in "0123456789abcdef" for char in ticket_id)
            ):
                return False
            path = f"{self.collection}/{ticket_id}"
            expected = {"id": ticket_id, "title": title, "status": "closed"}
            return (
                probe.record(runtime, f"{path}/close", data={}) == expected
                and probe.record(runtime, path) == expected
            )

        return FunctionalCheck(
            "ticket_workflow", "an operator can open and close a ticket", close_ticket
        )


def make_plugin(spec: PluginSpec) -> ServicePlugin:
    port = spec.params.get("port", 8080)
    if type(port) is not int:
        raise TypeError("tickets_app params.port must be an integer")
    return TicketsApp(port)
