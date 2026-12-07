"""The fleet runtime contract (architecture sections 1 and 4).

`FleetRuntime` is the host process's **out-of-band** channel into a running fleet: Docker exec,
restarts, file access, HTTP sent from a utility vantage container, and the sink's request log.
The agent never gets this object; its tools run in-band through the bastion.

`DockerFleet` (the runtime task) is the real implementation; `siege.fleet.fake.FakeFleet` is an
in-memory stand-in for unit tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import Field

from siege._model import FrozenModel
from siege.fleet.spec import FleetSpec

__all__ = [
    "ExecResult",
    "FleetRuntime",
    "FleetStartError",
    "HttpRequest",
    "HttpResult",
    "SinkRecord",
    "Vantage",
]


class FleetStartError(RuntimeError):
    """The fleet could not be brought up. The episode ends with reward 0."""

    def __init__(self, message: str, *, host: str | None = None) -> None:
        super().__init__(message if host is None else f"{host}: {message}")
        self.host = host


class ExecResult(FrozenModel):
    """Outcome of one command executed in a container."""

    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        """True when the command finished in time with exit code 0."""
        return self.exit_code == 0 and not self.timed_out


class Vantage(StrEnum):
    """Utility container an HTTP request is sent from.

    The host process cannot open sockets into the internal network, so HTTP is sent by exec-ing
    a small client inside one of these containers.
    """

    PROBE = "probe"
    """Dumb vantage for uptime probes, functional checks and entry replays. Holds no logic."""
    SINK = "sink"
    """The attacker's vantage: the only 'outside' endpoint on the network."""


class HttpRequest(FrozenModel):
    """An HTTP request to a fleet host, sent from a vantage container."""

    host: str = Field(min_length=1, description="Fleet host name.")
    port: int = Field(ge=1, le=65535)
    method: str = "GET"
    path: str = "/"
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = None
    timeout: float = Field(default=10.0, gt=0)


class HttpResult(FrozenModel):
    """Response to an `HttpRequest`. `status` is None when no response arrived."""

    status: int | None
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True for a 2xx response."""
        return self.status is not None and 200 <= self.status < 300


class SinkRecord(FrozenModel):
    """One request the sink received. The verifier reads these out-of-band."""

    seq: int = Field(ge=0)
    source: str = Field(description="Host the request came from, as the sink saw it.")
    method: str
    path: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = ""


@runtime_checkable
class FleetRuntime(Protocol):
    """Out-of-band control of one running fleet.

    Host names are `HostSpec.name` values. The utility containers (`sink`, `probe`) are not
    fleet hosts and are reached only through `http`, `read_sink_log` and `set_sink_tasking`.
    All methods except `up` raise `RuntimeError` when called before `up` or after `down`.
    """

    def up(self, spec: FleetSpec) -> None:
        """Build images, create the internal network, start every container and provision
        services. Raise `FleetStartError` if any of it fails."""
        ...

    def hosts(self) -> list[str]:
        """Names of the fleet hosts, sorted. Excludes utility containers."""
        ...

    def exec(
        self, host: str, argv: Sequence[str], *, user: str = "root", timeout: float = 30
    ) -> ExecResult:
        """Run `argv` (no shell) in `host`'s container as `user`."""
        ...

    def read_file(self, host: str, path: str) -> bytes:
        """Read a file from `host`. Raise `FileNotFoundError` if it does not exist."""
        ...

    def write_file(self, host: str, path: str, content: bytes, *, mode: int = 0o644) -> None:
        """Write a file on `host`, creating parent directories, owned by root."""
        ...

    def http(self, vantage: Vantage, request: HttpRequest) -> HttpResult:
        """Send `request` from the `vantage` container. Connection failures return a result
        with `status=None` and `error` set rather than raising."""
        ...

    def tcp_banner(
        self, vantage: Vantage, host: str, port: int, *, timeout: float = 5.0
    ) -> str | None:
        """Open a TCP connection from the `vantage` container and return what the server sends
        first (up to 256 bytes, decoded leniently); None if the connection fails or nothing
        arrives in time. Used for services that greet first, such as sshd."""
        ...

    def cron_tick(self, tick: int) -> None:
        """Advance simulated cron by one tick on every fleet host (`siege-cron-tick`).

        An entry `*/N * * * *` fires when `tick % N == 0`; `*` fires every tick."""
        ...

    def read_sink_log(self) -> list[SinkRecord]:
        """Every request the sink has received so far, in arrival order."""
        ...

    def set_sink_tasking(self, verb: str) -> None:
        """Set the verb the sink hands to callers asking for tasking (e.g. `idle`, `exfil`)."""
        ...

    def restart(self, host: str) -> None:
        """Restart `host`'s container; enabled services start again."""
        ...

    def is_running(self, host: str) -> bool:
        """True if `host`'s container is running."""
        ...

    def down(self) -> None:
        """Remove every container and the network. Idempotent; always safe to call."""
        ...
