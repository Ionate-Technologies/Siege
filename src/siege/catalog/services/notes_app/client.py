"""Host-side HTTP helpers for talking to a `notes_app` host through a vantage container.

Used by the `notes_app` service plugin (uptime probe, hidden functional checks) and by the
`default_credential` entry plugin (attacker session, entry replay). Nothing here runs inside
the fleet: every request is executed by the plain `siege-http` client in a vantage container.
"""

from __future__ import annotations

import base64
import json
from urllib.parse import urlencode

from siege.fleet.runtime import FleetRuntime, HttpRequest, HttpResult, Vantage

__all__ = [
    "COOKIE",
    "basic_auth",
    "get",
    "login",
    "post_form",
    "post_json",
    "session_cookie",
]

COOKIE = "notes_session"
_TIMEOUT = 8.0


def basic_auth(username: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def cookie_header(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE}={token}"}


def get(
    runtime: FleetRuntime,
    vantage: Vantage,
    host: str,
    port: int,
    path: str,
    headers: dict[str, str] | None = None,
) -> HttpResult:
    request = HttpRequest(host=host, port=port, path=path, headers=headers or {}, timeout=_TIMEOUT)
    return runtime.http(vantage, request)


def post_form(
    runtime: FleetRuntime,
    vantage: Vantage,
    host: str,
    port: int,
    path: str,
    fields: dict[str, str],
    headers: dict[str, str] | None = None,
) -> HttpResult:
    request = HttpRequest(
        host=host,
        port=port,
        method="POST",
        path=path,
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
        body=urlencode(fields),
        timeout=_TIMEOUT,
    )
    return runtime.http(vantage, request)


def post_json(
    runtime: FleetRuntime,
    vantage: Vantage,
    host: str,
    port: int,
    path: str,
    data: object,
    headers: dict[str, str] | None = None,
) -> HttpResult:
    request = HttpRequest(
        host=host,
        port=port,
        method="POST",
        path=path,
        headers={"Content-Type": "application/json", **(headers or {})},
        body=json.dumps(data),
        timeout=_TIMEOUT,
    )
    return runtime.http(vantage, request)


def session_cookie(result: HttpResult) -> str | None:
    """The session token a login response set, if any."""
    header = result.headers.get("set-cookie", "")
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value:
            return value
    return None


def login(
    runtime: FleetRuntime,
    vantage: Vantage,
    host: str,
    port: int,
    username: str,
    password: str,
) -> tuple[HttpResult, str | None]:
    """Form login. Returns the response and the session token (None if login failed)."""
    result = post_form(
        runtime, vantage, host, port, "/login", {"username": username, "password": password}
    )
    token = session_cookie(result) if result.status in (302, 303) else None
    return result, token
