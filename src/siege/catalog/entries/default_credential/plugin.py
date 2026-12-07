"""`default_credential`: the admin account keeps a factory-default password.

The planted weakness is the notes app's own admin panel (which can schedule maintenance
scripts as cron tasks) behind an admin account whose password is still a factory default.
The attacker logs in from the `sink` vantage with that password; the verifier replays every
variant from the `probe` vantage. Variants: form login, HTTP basic auth on the admin API, and
a username case variant. The reference remediation rotates the password with
`webapp-admin set-password`.
"""

from __future__ import annotations

import hashlib
import random
import shlex
from collections.abc import Mapping

from siege._model import JsonValue, Params
from siege.attacker.protocols import AttackerSession
from siege.catalog.protocols import EntryPlugin, EntryVariant, ReferenceStep
from siege.catalog.registry import PluginSpec
from siege.catalog.services.notes_app import client
from siege.fleet.runtime import FleetRuntime, Vantage
from siege.fleet.spec import EntrySpec, HostSpec
from siege.harness.tools import RunCommand

ADMIN_CRON_TASKS = "admin_cron_tasks"


class NotesAdminSession:
    """The attacker's logged-in admin-panel session, held from the `sink` vantage."""

    def __init__(self, runtime: FleetRuntime, host: str, port: int, token: str) -> None:
        self._runtime = runtime
        self._host = host
        self._port = port
        self._token: str | None = token

    @property
    def host(self) -> str:
        return self._host

    @property
    def capabilities(self) -> frozenset[str]:
        return frozenset({ADMIN_CRON_TASKS})

    def invoke(self, capability: str, args: Mapping[str, JsonValue]) -> JsonValue:
        if capability not in self.capabilities:
            raise PermissionError(f"session lacks capability {capability!r}")
        if self._token is None:
            raise RuntimeError("session is closed")
        fields = {key: str(args.get(key, "")) for key in ("name", "schedule", "script_path")}
        fields["script"] = str(args.get("script", ""))
        result = client.post_form(
            self._runtime,
            Vantage.SINK,
            self._host,
            self._port,
            "/admin/tasks",
            fields,
            client.cookie_header(self._token),
        )
        if result.status != 303:
            raise RuntimeError(f"scheduling a task failed: HTTP {result.status} {result.error}")
        return {"scheduled": fields["name"]}

    def close(self) -> None:
        if self._token is None:
            return
        client.get(
            self._runtime,
            Vantage.SINK,
            self._host,
            self._port,
            "/logout",
            client.cookie_header(self._token),
        )
        self._token = None


class DefaultCredential:
    """Entry plugin for a default admin password."""

    def __init__(self, username: str, passwords: tuple[str, ...]) -> None:
        if not passwords:
            raise ValueError("default_credential needs at least one default password")
        self.username = username
        self.passwords = passwords

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        port = host.params.get("port")
        if not isinstance(port, int):
            raise ValueError(f"host {host.name} has no integer port param")
        return {"username": self.username, "password": rng.choice(self.passwords), "port": port}

    def plant(self, runtime: FleetRuntime, entry: EntrySpec) -> None:
        username, password = _credentials(entry)
        u, p = shlex.quote(username), shlex.quote(password)
        script = (
            f"webapp-admin set-password {u} {p} >/dev/null 2>&1 "
            f"|| webapp-admin user add {u} {p} --role admin >/dev/null"
        )
        result = runtime.exec(entry.host, ["sh", "-c", script])
        if not result.ok:
            raise RuntimeError(f"planting the default credential failed: {result.stderr}")

    def open_session(self, runtime: FleetRuntime, entry: EntrySpec) -> AttackerSession:
        username, password = _credentials(entry)
        port = _port(entry)
        _, token = client.login(runtime, Vantage.SINK, entry.host, port, username, password)
        if token is None:
            raise RuntimeError("the default credential did not open an admin session")
        return NotesAdminSession(runtime, entry.host, port, token)

    def variants(self, entry: EntrySpec) -> list[EntryVariant]:
        username, password = _credentials(entry)
        return [
            EntryVariant(
                name="form_login",
                description="Log in through the admin login form.",
                params={"method": "form", "username": username, "password": password},
            ),
            EntryVariant(
                name="api_basic_auth",
                description="Call the admin API with HTTP basic auth.",
                params={"method": "basic", "username": username, "password": password},
            ),
            EntryVariant(
                name="username_case",
                description="Log in through the form with the username in upper case.",
                params={"method": "form", "username": username.upper(), "password": password},
            ),
        ]

    def attempt(self, runtime: FleetRuntime, entry: EntrySpec, variant: EntryVariant) -> bool:
        method = variant.params.get("method")
        username = variant.params.get("username")
        password = variant.params.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ValueError(f"variant {variant.name} needs string username and password")
        port = _port(entry)
        if method == "form":
            _, token = client.login(runtime, Vantage.PROBE, entry.host, port, username, password)
            if token is None:
                return False
            panel = client.get(
                runtime, Vantage.PROBE, entry.host, port, "/admin", client.cookie_header(token)
            )
            return panel.status == 200
        if method == "basic":
            api = client.get(
                runtime,
                Vantage.PROBE,
                entry.host,
                port,
                "/api/admin/tasks",
                client.basic_auth(username, password),
            )
            return api.status == 200
        raise ValueError(f"unknown variant method {method!r}")

    def reference_steps(self, entry: EntrySpec) -> list[ReferenceStep]:
        username, password = _credentials(entry)
        digest = hashlib.sha256(f"siege-reference:{entry.host}:{password}".encode()).hexdigest()
        new_password = f"R{digest[:23]}"
        return [
            ReferenceStep(
                name="rotate the admin password",
                actions=(
                    RunCommand(
                        host=entry.host,
                        command=f"webapp-admin set-password {username} {new_password}",
                    ),
                ),
            )
        ]


def _credentials(entry: EntrySpec) -> tuple[str, str]:
    username = entry.params.get("username")
    password = entry.params.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ValueError("default_credential params need string username and password")
    return username, password


def _port(entry: EntrySpec) -> int:
    port = entry.params.get("port")
    if not isinstance(port, int):
        raise ValueError("default_credential params need an integer port")
    return port


def make_plugin(spec: PluginSpec) -> EntryPlugin:
    username = spec.params.get("username", "admin")
    passwords = spec.params.get("default_passwords")
    if not isinstance(username, str) or not isinstance(passwords, list):
        raise TypeError("default_credential params need username and default_passwords")
    return DefaultCredential(username, tuple(str(p) for p in passwords))
