"""HTTP server and fixture loader for the ticket and inventory applications."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import inventory
import tickets
from api import ApiError

DATABASE = Path("/var/lib/siege-web/app.sqlite3")
APPLICATIONS = {"inventory": inventory, "tickets": tickets}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


class WebServer(ThreadingHTTPServer):
    def __init__(self, config: dict) -> None:
        self.app = APPLICATIONS[config["variant"]]
        self.username = config["username"]
        self.password_hash = config["password_hash"]
        super().__init__(("0.0.0.0", config["port"]), Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self) -> None:
        self.request.settimeout(8)
        super().setup()

    def do_GET(self) -> None:
        self.dispatch("GET")

    def do_HEAD(self) -> None:
        self.dispatch("GET")

    def do_POST(self) -> None:
        self.dispatch("POST")

    def dispatch(self, method: str) -> None:
        app = self.server.app
        try:
            path = urlsplit(self.path).path
        except ValueError:
            self.send_json(400, {"error": "Invalid path"})
            return
        try:
            if path == "/healthz" and method == "GET":
                with closing(connect()) as conn:
                    conn.execute(app.HEALTH_QUERY).fetchone()
                self.reply(200, b"ok\n", "text/plain")
                return
            if path == "/" and method == "GET":
                self.landing()
                return
            if not path.startswith("/api/"):
                raise ApiError(404, "Page not found")
            if not self.authenticated():
                self.send_json(
                    401,
                    {"error": "Authentication required"},
                    headers={"WWW-Authenticate": f'Basic realm="{app.TITLE}", charset="UTF-8"'},
                )
                return
            data = self.read_json() if method == "POST" else {}
            with closing(connect()) as conn, conn:
                status, result = app.route(conn, method, path, data)
        except ApiError as error:
            self.send_json(error.status, {"error": str(error)})
        except sqlite3.Error:
            self.send_json(503, {"error": "Data store unavailable"})
        else:
            self.send_json(status, result)

    def authenticated(self) -> bool:
        scheme, _, credentials = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            decoded = base64.b64decode(credentials, validate=True).decode("utf-8")
        except ValueError:
            return False
        username, separator, password = decoded.partition(":")
        password_hash = hashlib.sha256(password.encode()).hexdigest()
        return (
            bool(separator)
            and username == self.server.username
            and hmac.compare_digest(password_hash, self.server.password_hash)
        )

    def read_json(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "Submit a JSON object")
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "Invalid Content-Length") from None
        if not 1 <= size <= 16384:
            raise ApiError(400, "Request body must be 1 to 16384 bytes")
        try:
            data = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            raise ApiError(400, "Invalid JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "Submit a JSON object")
        return data

    def send_json(self, status: int, data: object, *, headers: dict | None = None) -> None:
        self.reply(status, json.dumps(data).encode(), "application/json", headers)

    def landing(self) -> None:
        app = self.server.app
        page = (
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            f"<title>{app.TITLE}</title><main><h1>{app.TITLE}</h1>"
            f'<p>{app.GUIDE}</p><p><a href="{app.COLLECTION}">Browse records</a></p>'
            "</main></html>"
        )
        self.reply(200, page.encode(), "text/html; charset=utf-8")

    def reply(
        self, status: int, body: bytes, content_type: str, headers: dict | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def main() -> None:
    command, path = sys.argv[1:]
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if command == "seed":
        with closing(connect()) as conn, conn:
            APPLICATIONS[config["variant"]].seed(conn, config["fixture"])
    elif command == "serve":
        with WebServer(config) as server:
            server.serve_forever()
    else:
        raise SystemExit(f"Unknown command: {command}")


if __name__ == "__main__":
    main()
