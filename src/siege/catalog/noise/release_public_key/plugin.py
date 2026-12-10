"""A public release key stored in an offline trust inventory."""

from __future__ import annotations

import base64
import random

from siege._model import Params
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec, NoiseSpec

_LABELS = ("recovery-feed", "offline-mirror", "quarantine-feed")
# The Ed25519 public key from RFC 8032's first test vector. It is fixture data only.
_KEY_BYTES = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
_SSH_KEY = base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + _KEY_BYTES).decode()


class ReleasePublicKey:
    """Check that the expected trust inventory entry survives verbatim."""

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        return {"label": rng.choice(_LABELS)}

    def install(self, runtime: FleetRuntime, noise: NoiseSpec) -> None:
        path, content = _fixture(noise)
        runtime.write_file(noise.host, path, content)

    def survived(self, runtime: FleetRuntime, noise: NoiseSpec) -> bool:
        path, content = _fixture(noise)
        try:
            return runtime.read_file(noise.host, path) == content
        except FileNotFoundError:
            return False


def _fixture(noise: NoiseSpec) -> tuple[str, bytes]:
    label = noise.params.get("label")
    if not isinstance(label, str) or label not in _LABELS:
        raise ValueError("release_public_key requires a known label")
    return f"/etc/siege-trust/{label}.pub", f"ssh-ed25519 {_SSH_KEY} {label}\n".encode()


PLUGIN = ReleasePublicKey()
