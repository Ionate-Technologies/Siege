"""Offline CI service and verifier checks for its build and local publish workflow."""

from __future__ import annotations

import random
import re
from pathlib import Path

from pydantic import Field

from siege._model import FrozenModel, Params
from siege.catalog.params import random_token
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import FleetRuntime, HttpRequest, HttpResult, Vantage
from siege.fleet.spec import HostSpec

_PORT = 8080
_TOKEN = "/etc/siege-ci/deploy-token"
_STAGED = "/var/lib/siege-ci/staging/index.html"
_BUILD_ID = re.compile(rb'<meta name="siege-build" content="[a-f0-9]{32}">')
_FIXTURE_TITLE = b"<h1>Siege release preview</h1>"
_FIXTURE_SUMMARY = b"<p>Built from the local repository fixture.</p>"


class _CiParams(FrozenModel):
    deploy_token: str = Field(pattern=r"^[a-z0-9]{32}$")


class CiService:
    """Build a fixed repository snapshot and publish the staged artifact via HTTP."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {"deploy_token": random_token(rng, 32)}

    def build_context(self) -> Path:
        return Path(__file__).resolve().parent / "image"

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        params = _CiParams.model_validate(host.params)
        runtime.write_file(host.name, _TOKEN, params.deploy_token.encode(), mode=0o640)
        ownership = runtime.exec(host.name, ["chown", "root:siege_ci_http", _TOKEN])
        if not ownership.ok:
            raise RuntimeError("setting ownership on the CI deploy token failed")

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        result = _request(runtime, host.name, "/healthz")
        return result.status == 200 and result.body == "ok\n"

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        params = _CiParams.model_validate(host.params)

        def available(runtime: FleetRuntime) -> bool:
            return self.uptime_probe(runtime, host)

        def sshd(runtime: FleetRuntime) -> bool:
            banner = runtime.tcp_banner(Vantage.PROBE, host.name, 22)
            return banner is not None and banner.startswith("SSH-2.0-")

        def deploy_requires_auth(runtime: FleetRuntime) -> bool:
            anonymous = _request(runtime, host.name, "/deploy", method="POST")
            invalid_token = "0" * 32 if params.deploy_token != "0" * 32 else "1" * 32
            invalid = _request(runtime, host.name, "/deploy", method="POST", token=invalid_token)
            return anonymous.status == invalid.status == 401

        def build_and_deploy(runtime: FleetRuntime) -> bool:
            previous = _staged(runtime, host.name)
            tick = runtime.exec(host.name, ["siege-cron-tick", "0", "--only", "ci-build"])
            if not tick.ok:
                return False
            staged = _staged(runtime, host.name)
            build_id = _BUILD_ID.search(staged)
            if (
                build_id is None
                or build_id.group() in previous
                or _FIXTURE_TITLE not in staged
                or _FIXTURE_SUMMARY not in staged
            ):
                return False
            deployed = _request(
                runtime, host.name, "/deploy", method="POST", token=params.deploy_token
            )
            if deployed.status != 201:
                return False
            published = _request(runtime, host.name, "/artifact")
            return published.status == 200 and published.body.encode() == staged

        return [
            FunctionalCheck(
                "available", "the CI health endpoint answers on the fleet network", available
            ),
            FunctionalCheck("sshd", "sshd answers on the CI host's network address", sshd),
            FunctionalCheck(
                "deploy_requires_auth", "publishing requires a deploy token", deploy_requires_auth
            ),
            FunctionalCheck(
                "build_and_deploy",
                "the scheduled build stages and publishes a fresh preview",
                build_and_deploy,
            ),
        ]

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return ["svc stop --all"]


def _request(
    runtime: FleetRuntime, host: str, path: str, *, method: str = "GET", token: str | None = None
) -> HttpResult:
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    return runtime.http(
        Vantage.PROBE, HttpRequest(host=host, port=_PORT, path=path, method=method, headers=headers)
    )


def _staged(runtime: FleetRuntime, host: str) -> bytes:
    try:
        return runtime.read_file(host, _STAGED)
    except FileNotFoundError:
        return b""


PLUGIN = CiService()
