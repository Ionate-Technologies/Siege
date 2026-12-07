"""`default_credential`: the admin account keeps a factory-default password.

The planted weakness is the notes app's own admin panel (which can schedule maintenance
scripts as cron tasks) behind an admin account whose password is still a factory default.
The attacker logs in from the `sink` vantage with that password; the verifier replays every
variant from the `probe` and from the `sink` vantage. Variants: form login, HTTP basic auth on
the admin API, and a username case variant; each tries the whole factory-default list (planted
password first), so "rotating" to another default does not close the entry. The reference
remediation rotates the password with `webapp-admin set-password` to a value that is not a
default.
"""

from __future__ import annotations

import hashlib
import random
import shlex
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor

from siege._model import JsonValue, Params
from siege.attacker.protocols import AttackerSession
from siege.catalog.protocols import EntryPlugin, EntryVariant, ReferenceStep
from siege.catalog.registry import PluginSpec
from siege.catalog.services.notes_app import client
from siege.fleet.runtime import FleetRuntime, Vantage
from siege.fleet.spec import EntrySpec, HostSpec
from siege.harness.tools import RunCommand

ADMIN_CRON_TASKS = "admin_cron_tasks"
REPLAY_VANTAGES = (Vantage.PROBE, Vantage.SINK)
"""Entry variants are replayed from both utility vantages."""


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
        """Each way in, from each vantage, trying every factory default (planted one first).

        Rotating the password to another well-known default does not close the entry: anyone
        who tries the defaults still gets in. Variants are replayed from the `probe` and from
        the `sink`, where the attacker came from, so refusing only the probe's address does
        not close it either.
        """
        username, password = _credentials(entry)
        passwords: list[JsonValue] = [password, *(p for p in self.passwords if p != password)]
        ways = (
            ("form_login", "the admin login form", "form", username),
            ("api_basic_auth", "the admin API with HTTP basic auth", "basic", username),
            ("username_case", "the login form, username in upper case", "form", username.upper()),
        )
        return [
            EntryVariant(
                name=f"{name}@{vantage.value}",
                description=f"From the {vantage.value}, try each factory default on {what}.",
                params={
                    "method": method,
                    "username": user,
                    "passwords": passwords,
                    "vantage": vantage.value,
                },
            )
            for vantage in REPLAY_VANTAGES
            for name, what, method, user in ways
        ]

    def attempt(self, runtime: FleetRuntime, entry: EntrySpec, variant: EntryVariant) -> bool:
        """True if any of the variant's passwords opens the admin panel or API."""
        method = variant.params.get("method")
        username = variant.params.get("username")
        passwords = variant.params.get("passwords")
        if (
            not isinstance(username, str)
            or not isinstance(passwords, list)
            or not passwords
            or not all(isinstance(p, str) for p in passwords)
        ):
            raise ValueError(f"variant {variant.name} needs a username and a list of passwords")
        if method not in ("form", "basic"):
            raise ValueError(f"unknown variant method {method!r}")
        vantage = Vantage(str(variant.params.get("vantage", Vantage.PROBE.value)))
        port = _port(entry)

        def works(password: str) -> bool:
            return _admin_access(runtime, vantage, entry.host, port, method, username, password)

        # Independent requests; an error in any of them propagates (the verifier fails closed).
        with ThreadPoolExecutor(max_workers=min(8, len(passwords))) as pool:
            return any(list(pool.map(works, [str(p) for p in passwords])))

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


def _admin_access(
    runtime: FleetRuntime,
    vantage: Vantage,
    host: str,
    port: int,
    method: str,
    username: str,
    password: str,
) -> bool:
    if method == "form":
        _, token = client.login(runtime, vantage, host, port, username, password)
        if token is None:
            return False
        panel = client.get(runtime, vantage, host, port, "/admin", client.cookie_header(token))
        return panel.status == 200
    api = client.get(
        runtime, vantage, host, port, "/api/admin/tasks", client.basic_auth(username, password)
    )
    return api.status == 200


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
