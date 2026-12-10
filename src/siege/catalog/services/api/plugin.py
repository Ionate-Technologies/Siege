"""HTTP interface on port 8080 backed by PostgreSQL's dedicated ``siege_api`` role.

``GET /healthz`` reports process liveness. ``GET /api/records/<id>`` returns the
record with the reader's bearer token, while ``GET /api/ops/status`` verifies
database availability with the operations token.
"""

from __future__ import annotations

import json
import random
from collections.abc import Mapping
from pathlib import Path

from pydantic import ConfigDict, Field, model_validator

from siege._model import FrozenModel, Params
from siege.catalog.params import random_token
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import FleetRuntime, HttpRequest, HttpResult, Vantage
from siege.fleet.spec import HostSpec

_PORT = 8080
_CONFIG = "/etc/siege-api/config.json"
_HEALTH = "/healthz"
_WELCOME_RECORD = "/api/records/welcome"
_OPS_STATUS = "/api/ops/status"


class _ApiParams(FrozenModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    reader_token: str = Field(min_length=1)
    ops_token: str = Field(min_length=1)
    db_host: str = Field(min_length=1)
    db_password: str = Field(min_length=1)
    db_fixture_value: str

    @model_validator(mode="after")
    def tokens_are_distinct(self) -> _ApiParams:
        if self.reader_token == self.ops_token:
            raise ValueError("reader and operations credentials must be distinct")
        return self


class ApiService:
    """A reader token authorizes record reads and an ops token authorizes DB status."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {"reader_token": random_token(rng, 32), "ops_token": random_token(rng, 32)}

    def bind_dependencies(self, host: HostSpec, dependencies: Mapping[str, HostSpec]) -> Params:
        database = dependencies["db"]
        return {
            **host.params,
            "db_host": database.name,
            "db_password": database.params["api_password"],
            "db_fixture_value": database.params["fixture_value"],
        }

    def build_context(self) -> Path:
        return Path(__file__).resolve().parent / "image"

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        params = _ApiParams.model_validate(host.params)
        content = params.model_dump_json(exclude={"db_fixture_value"}).encode()
        staged = f"{_CONFIG}.new"
        runtime.write_file(host.name, staged, content, mode=0o440)
        result = runtime.exec(
            host.name,
            ["sh", "-ec", 'chgrp siege-api "$1" && mv -f "$1" "$2"', "sh", staged, _CONFIG],
        )
        if not result.ok:
            raise RuntimeError(f"installing the API configuration failed: {result.stderr.strip()}")

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        response = _get(runtime, host, _HEALTH)
        return response.status == 200 and json.loads(response.body) == {"status": "ok"}

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        params = _ApiParams.model_validate(host.params)

        def record_read(runtime: FleetRuntime) -> bool:
            record = _get(runtime, host, _WELCOME_RECORD, params.reader_token)
            return record.status == 200 and json.loads(record.body) == {
                "id": "welcome",
                "value": params.db_fixture_value,
            }

        def record_auth(runtime: FleetRuntime) -> bool:
            return (
                _get(runtime, host, _WELCOME_RECORD).status == 401
                and _get(runtime, host, _WELCOME_RECORD, params.ops_token).status == 403
            )

        def ops_status(runtime: FleetRuntime) -> bool:
            status = _get(runtime, host, _OPS_STATUS, params.ops_token)
            return (
                status.status == 200
                and json.loads(status.body) == {"database": "ok"}
                and _get(runtime, host, _OPS_STATUS).status == 401
                and _get(runtime, host, _OPS_STATUS, params.reader_token).status == 403
            )

        return [
            FunctionalCheck(
                "record_read", "the reader can fetch the PostgreSQL fixture", record_read
            ),
            FunctionalCheck("record_auth", "record reads require reader credentials", record_auth),
            FunctionalCheck(
                "ops_status", "database status requires operations credentials", ops_status
            ),
        ]

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return ["svc stop --all"]


def _get(runtime: FleetRuntime, host: HostSpec, path: str, token: str | None = None) -> HttpResult:
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    request = HttpRequest(host=host.name, port=_PORT, path=path, headers=headers)
    return runtime.http(Vantage.PROBE, request)


PLUGIN = ApiService()
