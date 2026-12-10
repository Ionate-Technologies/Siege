"""In-memory `FleetRuntime` for unit tests.

`FakeFleet` runs nothing. It records every call, returns scripted responses and keeps a simple
in-memory file system per host, which is enough to test loop mechanics, playbook orchestration
and verifier plumbing without Docker.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from siege.fleet.runtime import (
    ExecResult,
    FleetStartError,
    HttpRequest,
    HttpResult,
    SinkRecord,
    Vantage,
)
from siege.fleet.spec import FleetSpec

__all__ = ["ExecCall", "ExecHandler", "FakeFleet", "HttpCall"]

ExecHandler = Callable[[str, Sequence[str]], ExecResult | None]
"""Called with (host, argv); return a result to answer the call or None to fall through."""


@dataclass(frozen=True)
class ExecCall:
    """One recorded `exec` call."""

    host: str
    argv: tuple[str, ...]
    user: str


@dataclass(frozen=True)
class HttpCall:
    """One recorded `http` call."""

    vantage: Vantage
    request: HttpRequest


@dataclass
class FakeFleet:
    """In-memory fleet runtime.

    Exec responses are resolved in order: exact `(host, argv)` responses added with
    `add_exec_response`, then handlers added with `add_exec_handler`, then `default_exec`.
    HTTP responses are keyed by `(host, path)`; unknown requests get `default_http`.
    """

    fail_on_up: str | None = None
    """When set, `up` raises `FleetStartError` with this message."""
    default_exec: ExecResult = field(default_factory=lambda: ExecResult(exit_code=0))
    default_http: HttpResult = field(
        default_factory=lambda: HttpResult(status=None, error="no scripted response")
    )
    spec: FleetSpec | None = None
    exec_calls: list[ExecCall] = field(default_factory=list)
    http_calls: list[HttpCall] = field(default_factory=list)
    restarts: list[str] = field(default_factory=list)
    ticks: list[int] = field(default_factory=list)
    sink_tasking: str | None = None
    files: dict[tuple[str, str], bytes] = field(default_factory=dict)
    sink_log: list[SinkRecord] = field(default_factory=list)
    banners: dict[tuple[str, int], str] = field(default_factory=dict)
    """What `tcp_banner` returns for `(host, port)` while the host runs (None if unlisted)."""
    _running: dict[str, bool] = field(default_factory=dict)
    _exec_responses: dict[tuple[str, tuple[str, ...]], ExecResult] = field(default_factory=dict)
    _exec_handlers: list[ExecHandler] = field(default_factory=list)
    _http_responses: dict[tuple[str, str], HttpResult] = field(default_factory=dict)
    _up: bool = False

    # -- scripting helpers -------------------------------------------------------------------

    def add_exec_response(self, host: str, argv: Sequence[str], result: ExecResult) -> None:
        """Answer exactly this `(host, argv)` with `result`."""
        self._exec_responses[(host, tuple(argv))] = result

    def add_exec_handler(self, handler: ExecHandler) -> None:
        """Consult `handler` for exec calls with no exact response."""
        self._exec_handlers.append(handler)

    def add_http_response(self, host: str, path: str, result: HttpResult) -> None:
        """Answer requests to `host` at `path` (any vantage, any method) with `result`."""
        self._http_responses[(host, path)] = result

    def record_sink(
        self, source: str, path: str, body: str = "", *, method: str = "POST"
    ) -> SinkRecord:
        """Append a request to the sink log as if `source` had sent it."""
        record = SinkRecord(
            seq=len(self.sink_log), source=source, method=method, path=path, body=body
        )
        self.sink_log.append(record)
        return record

    def stop(self, host: str) -> None:
        """Simulate `host` crashing."""
        self._require(host)
        self._running[host] = False

    # -- FleetRuntime ------------------------------------------------------------------------

    def up(self, spec: FleetSpec) -> None:
        if self.fail_on_up is not None:
            raise FleetStartError(self.fail_on_up)
        self.spec = spec
        self._running = {host.name: True for host in spec.hosts}
        self._up = True

    def hosts(self) -> list[str]:
        self._require_up()
        return sorted(self._running)

    def exec(
        self, host: str, argv: Sequence[str], *, user: str = "root", timeout: float = 30
    ) -> ExecResult:
        self._require(host)
        self.exec_calls.append(ExecCall(host=host, argv=tuple(argv), user=user))
        exact = self._exec_responses.get((host, tuple(argv)))
        if exact is not None:
            return exact
        for handler in self._exec_handlers:
            result = handler(host, argv)
            if result is not None:
                return result
        return self.default_exec

    def read_file(self, host: str, path: str) -> bytes:
        self._require(host)
        try:
            return self.files[(host, path)]
        except KeyError:
            raise FileNotFoundError(f"{host}:{path}") from None

    def write_file(self, host: str, path: str, content: bytes, *, mode: int = 0o644) -> None:
        self._require(host)
        self.files[(host, path)] = content

    def http(self, vantage: Vantage, request: HttpRequest) -> HttpResult:
        self._require_up()
        self.http_calls.append(HttpCall(vantage=vantage, request=request))
        if not self._running.get(request.host, False):
            return HttpResult(status=None, error=f"host {request.host} unreachable")
        return self._http_responses.get((request.host, request.path), self.default_http)

    def tcp_banner(
        self,
        vantage: Vantage,
        host: str,
        port: int,
        *,
        timeout: float = 5.0,
        request: bytes = b"",
    ) -> str | None:
        self._require_up()
        if not self._running.get(host, False):
            return None
        return self.banners.get((host, port))

    def cron_tick(self, tick: int) -> None:
        self._require_up()
        self.ticks.append(tick)

    def read_sink_log(self) -> list[SinkRecord]:
        self._require_up()
        return list(self.sink_log)

    def set_sink_tasking(self, verb: str) -> None:
        self._require_up()
        self.sink_tasking = verb

    def restart(self, host: str) -> None:
        self._require(host)
        self.restarts.append(host)
        self._running[host] = True

    def is_running(self, host: str) -> bool:
        self._require(host)
        return self._running[host]

    def down(self) -> None:
        self._running = {}
        self._up = False

    # -- internals ---------------------------------------------------------------------------

    def _require_up(self) -> None:
        if not self._up:
            raise RuntimeError("fleet is not up")

    def _require(self, host: str) -> None:
        self._require_up()
        if host not in self._running:
            raise KeyError(f"unknown host {host!r}")
