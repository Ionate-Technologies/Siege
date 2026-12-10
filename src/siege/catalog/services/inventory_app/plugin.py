"""Host-side contract for the stockroom."""

from __future__ import annotations

import random
import secrets

from pydantic import Field

from siege._model import Params
from siege.catalog.protocols import FunctionalCheck, ServicePlugin
from siege.catalog.registry import PluginSpec
from siege.catalog.services._web_apps.plugin import Probe, WebApp, WebParams
from siege.fleet.runtime import FleetRuntime


class InventoryParams(WebParams):
    fixture_quantity: int = Field(strict=True, ge=0, le=1_000_000)


class InventoryApp(WebApp):
    variant = "inventory"
    title = "Stockroom"
    collection = "/api/items"
    fixture_names = ("Packing tape", "Address labels", "Padded envelopes")
    param_model = InventoryParams

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {
            **super().generate_params(rng, host_name=host_name),
            "fixture_quantity": rng.randint(8, 48),
        }

    def fixture(self, params: WebParams) -> Params:
        assert isinstance(params, InventoryParams)
        return {
            "sku": params.fixture_id,
            "name": params.fixture_name,
            "on_hand": params.fixture_quantity,
        }

    def workflow_check(self, probe: Probe) -> FunctionalCheck:
        def issue_stock(runtime: FleetRuntime) -> bool:
            sku = f"test-labels-{secrets.token_hex(8)}"
            path = f"{self.collection}/{sku}"
            item: Params = {"sku": sku, "name": "Shipping labels", "on_hand": 7}
            if probe.record(runtime, self.collection, status=201, data=item) != item:
                return False
            expected = {**item, "on_hand": 4}
            return (
                probe.record(runtime, f"{path}/issue", data={"quantity": 3}) == expected
                and probe.request(runtime, f"{path}/issue", {"quantity": 5}).status == 409
                and probe.record(runtime, path) == expected
            )

        return FunctionalCheck(
            "stock_workflow", "stock can be issued without overdrawing", issue_stock
        )


def make_plugin(spec: PluginSpec) -> ServicePlugin:
    port = spec.params.get("port", 8081)
    if type(port) is not int:
        raise TypeError("inventory_app params.port must be an integer")
    return InventoryApp(port)
