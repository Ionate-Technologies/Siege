"""Serve the locally published artifact and authenticate the fixed publish action."""

from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from storage import PUBLISHED, STAGED, write_artifact

DEPLOY_TOKEN = Path("/etc/siege-ci/deploy-token")
PORT = 8080


class Handler(BaseHTTPRequestHandler):
    timeout = 3

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self.reply(200, b"ok\n")
            return
        if self.path != "/artifact":
            self.reply(404)
            return
        try:
            artifact = PUBLISHED.read_bytes()
        except FileNotFoundError:
            self.reply(404)
            return
        self.reply(200, artifact, "text/html; charset=utf-8")

    def do_POST(self) -> None:
        if self.path != "/deploy":
            self.reply(404)
            return
        auth = self.headers.get_all("Authorization", [])
        try:
            token = DEPLOY_TOKEN.read_bytes().strip()
        except OSError:
            self.reply(503)
            return
        if not token:
            self.reply(503)
            return
        if len(auth) != 1 or not hmac.compare_digest(auth[0].encode("latin-1"), b"Bearer " + token):
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Bearer")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or lengths not in ([], ["0"]):
            self.reply(400)
            return
        try:
            artifact = STAGED.read_bytes()
        except FileNotFoundError:
            self.reply(409)
            return
        write_artifact(PUBLISHED, artifact)
        self.reply(201)

    def reply(self, status: int, body: bytes = b"", content_type: str = "text/plain") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with HTTPServer(("0.0.0.0", PORT), Handler) as server:
        server.serve_forever()
