"""`default_credential`: the admin account keeps a factory-default password.

Variants: form login, HTTP basic auth on the API, and a username case variant. The reference
remediation rotates the password with `webapp-admin set-password`.
"""

from __future__ import annotations

import hashlib
import random

from siege._model import Params
from siege.attacker.protocols import AttackerSession
from siege.catalog.protocols import EntryPlugin, EntryVariant, ReferenceStep
from siege.catalog.registry import PluginSpec
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import EntrySpec, HostSpec
from siege.harness.tools import RunCommand

_PENDING = "implemented in the runtime task"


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
        raise NotImplementedError(_PENDING)

    def open_session(self, runtime: FleetRuntime, entry: EntrySpec) -> AttackerSession:
        raise NotImplementedError(_PENDING)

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
        raise NotImplementedError(_PENDING)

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


def make_plugin(spec: PluginSpec) -> EntryPlugin:
    username = spec.params.get("username", "admin")
    passwords = spec.params.get("default_passwords")
    if not isinstance(username, str) or not isinstance(passwords, list):
        raise TypeError("default_credential params need username and default_passwords")
    return DefaultCredential(username, tuple(str(p) for p in passwords))
