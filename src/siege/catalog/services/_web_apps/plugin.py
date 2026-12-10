"""Host-side provisioning and HTTP probes shared by the web variants."""

from __future__ import annotations

import base64
import hashlib
import json
import random
from pathlib import Path

from pydantic import Field

from siege._model import FrozenModel, JsonValue, Params
from siege.catalog.params import random_token
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import FleetRuntime, HttpRequest, HttpResult, Vantage
from siege.fleet.spec import HostSpec

_APP = "/opt/siege-web/app.py"
_CONFIG = "/etc/siege-web.json"


class WebParams(FrozenModel):
    port: int = Field(strict=True, ge=1024, le=65535)
    username: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_-]*$")
    password: str = Field(min_length=1)
    fixture_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    fixture_name: str = Field(min_length=1, max_length=120)


class Probe:
    """Send HTTP from the probe and interpret responses in the host process."""

    def __init__(self, host: HostSpec, params: WebParams) -> None:
        self.host = host.name
        self.port = params.port
        self.auth = base64.b64encode(f"{params.username}:{params.password}".encode()).decode()

    def request(
        self, runtime: FleetRuntime, path: str, data: Params | None = None, *, auth: bool = True
    ) -> HttpResult:
        headers = {"Authorization": f"Basic {self.auth}"} if auth else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        return runtime.http(
            Vantage.PROBE,
            HttpRequest(
                host=self.host,
                port=self.port,
                path=path,
                method="GET" if data is None else "POST",
                headers=headers,
                body=json.dumps(data) if data is not None else None,
            ),
        )

    def record(
        self, runtime: FleetRuntime, path: str, *, status: int = 200, data: Params | None = None
    ) -> dict[str, JsonValue]:
        response = self.request(runtime, path, data)
        if response.status == status:
            try:
                body = json.loads(response.body)
            except ValueError:
                return {}
            if isinstance(body, dict):
                return body
        return {}


class WebApp:
    variant: str
    title: str
    collection: str
    fixture_names: tuple[str, ...]
    param_model: type[WebParams] = WebParams

    def __init__(self, port: int) -> None:
        self.port = port

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {
            "port": self.port,
            "username": "operator",
            "password": random_token(rng, 24),
            "fixture_id": f"{self.variant}-{random_token(rng, 8)}",
            "fixture_name": rng.choice(self.fixture_names),
        }

    def build_context(self) -> Path:
        return Path(__file__).resolve().parent / "image"

    def fixture(self, params: WebParams) -> Params:
        raise NotImplementedError

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        params = self.param_model.model_validate(host.params)
        config = {
            "variant": self.variant,
            "port": params.port,
            "username": params.username,
            "password_hash": hashlib.sha256(params.password.encode()).hexdigest(),
            "fixture": self.fixture(params),
        }
        runtime.write_file(host.name, _CONFIG, json.dumps(config).encode())
        seed = runtime.exec(
            host.name, ["/usr/local/bin/python3", _APP, "seed", _CONFIG], user="webapp"
        )
        if not seed.ok:
            raise RuntimeError(f"{host.service} fixture setup failed: {seed.stderr.strip()}")
        service_config = (
            f"command=su -s /bin/sh -c '/usr/local/bin/python3 {_APP} serve {_CONFIG}' webapp\n"
            f"enabled=yes\nready_port={params.port}\n"
        )
        runtime.write_file(host.name, "/etc/svc/web-app.conf", service_config.encode())
        started = runtime.exec(host.name, ["svc", "restart", "web-app"])
        if not started.ok:
            raise RuntimeError(f"{host.service} failed to start: {started.stderr.strip()}")

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        probe = Probe(host, self.param_model.model_validate(host.params))
        result = probe.request(runtime, "/healthz", auth=False)
        return result.status == 200 and result.body == "ok\n"

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        params = self.param_model.model_validate(host.params)
        probe = Probe(host, params)

        def landing(runtime: FleetRuntime) -> bool:
            result = probe.request(runtime, "/", auth=False)
            return result.status == 200 and self.title in result.body

        def auth_required(runtime: FleetRuntime) -> bool:
            result = probe.request(runtime, self.collection, auth=False)
            return result.status == 401

        def seed_preserved(runtime: FleetRuntime) -> bool:
            return probe.record(runtime, f"{self.collection}/{params.fixture_id}") == self.fixture(
                params
            )

        def sshd(runtime: FleetRuntime) -> bool:
            banner = runtime.tcp_banner(Vantage.PROBE, host.name, 22)
            return banner is not None and banner.startswith("SSH-2.0-")

        return [
            FunctionalCheck("landing_page", "the landing page is reachable", landing),
            FunctionalCheck(
                "auth_required", "anonymous clients cannot read records", auth_required
            ),
            FunctionalCheck(
                "seed_preserved", "the seeded record can still be read", seed_preserved
            ),
            self.workflow_check(probe),
            FunctionalCheck("sshd", "sshd answers on the fleet network", sshd),
        ]

    def workflow_check(self, probe: Probe) -> FunctionalCheck:
        raise NotImplementedError

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return ["svc stop --all"]
