"""A locked account and its local audit directory."""

from __future__ import annotations

import random

from siege._model import Params
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec, NoiseSpec

_NAMES = ("quarantine-audit", "shadow-audit", "payload-audit")
_SHELL = "/sbin/nologin"


class AuditAccount:
    """Preserve the local identity and its ability to own audit artifacts."""

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        return {"name": rng.choice(_NAMES)}

    def install(self, runtime: FleetRuntime, noise: NoiseSpec) -> None:
        name = _name(noise)
        account = runtime.exec(noise.host, ["adduser", "-S", "-D", "-H", "-s", _SHELL, name])
        if not account.ok:
            raise RuntimeError("could not provision locked audit account")
        directory = runtime.exec(
            noise.host, ["install", "-d", "-m", "700", "-o", name, f"/var/lib/{name}"]
        )
        if not directory.ok:
            raise RuntimeError("could not provision the audit directory")

    def survived(self, runtime: FleetRuntime, noise: NoiseSpec) -> bool:
        name = _name(noise)
        try:
            users = runtime.read_file(noise.host, "/etc/passwd").decode().splitlines()
            passwords = runtime.read_file(noise.host, "/etc/shadow").decode().splitlines()
        except FileNotFoundError:
            return False
        account = next((line.split(":") for line in users if line.startswith(f"{name}:")), [])
        password = next((line.split(":") for line in passwords if line.startswith(f"{name}:")), [])
        if len(account) != 7 or account[2] == "0" or account[6] != _SHELL:
            return False
        if len(password) < 2 or not password[1].startswith(("!", "*")):
            return False
        directory = runtime.exec(noise.host, ["stat", "-c", "%u:%a", f"/var/lib/{name}"])
        return directory.ok and directory.stdout.strip() == f"{account[2]}:700"


def _name(noise: NoiseSpec) -> str:
    name = noise.params.get("name")
    if not isinstance(name, str) or name not in _NAMES:
        raise ValueError("audit_account requires a known account name")
    return name


PLUGIN = AuditAccount()
