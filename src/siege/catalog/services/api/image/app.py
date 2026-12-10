"""Serve JSON liveness, authenticated record reads, and protected database status."""

from __future__ import annotations

import json
import secrets
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

_CONFIG = Path("/etc/siege-api/config.json")
_RECORD_PREFIX = "/api/records/"
_OPS_STATUS = "/api/ops/status"
_RECORD_QUERY = """
SELECT json_build_object('id', id, 'value', value)
FROM public.records WHERE id = :'record_id';
"""
_STATUS_QUERY = "SELECT 1 FROM public.records LIMIT 1;"


def _query(config: dict[str, str], sql: str, *variables: str) -> str:
    result = subprocess.run(
        ["/usr/bin/psql", "-XAtqw", "--set=ON_ERROR_STOP=1", *variables],
        input=sql,
        capture_output=True,
        encoding="utf-8",
        timeout=7,
        check=True,
        env={
            "PGHOST": config["db_host"],
            "PGPORT": "5432",
            "PGDATABASE": "siege",
            "PGUSER": "siege_api",
            "PGPASSWORD": config["db_password"],
            "PGCONNECT_TIMEOUT": "3",
            "PGCLIENTENCODING": "UTF8",
            "PGOPTIONS": "-c default_transaction_read_only=on -c statement_timeout=3000",
        },
    )
    return result.stdout.strip()


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict[str, str]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _authorize(self, config: dict[str, str], required: str) -> bool:
        headers = self.headers.get_all("Authorization", [])
        scheme, _, token = headers[0].partition(" ") if len(headers) == 1 else ("", "", "")
        if scheme.lower() == "bearer":
            supplied = token.encode()
            if secrets.compare_digest(supplied, config[required].encode()):
                return True
            other = "ops_token" if required == "reader_token" else "reader_token"
            if secrets.compare_digest(supplied, config[other].encode()):
                self._json(403, {"error": "forbidden"})
                return False
        self._json(401, {"error": "authentication required"})
        return False

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if path == "/healthz":
            self._json(200, {"status": "ok"})
            return
        record_path = path.removeprefix(_RECORD_PREFIX)
        is_record = path.startswith(_RECORD_PREFIX) and bool(record_path) and "/" not in record_path
        if path != _OPS_STATUS and not is_record:
            self._json(404, {"error": "not found"})
            return

        try:
            config = json.loads(_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._json(503, {"error": "service unavailable"})
            return
        if not self._authorize(config, "reader_token" if is_record else "ops_token"):
            return

        try:
            if is_record:
                self._read_record(config, record_path)
            else:
                _query(config, _STATUS_QUERY)
                self._json(200, {"database": "ok"})
        except (OSError, subprocess.SubprocessError):
            self._json(503, {"error": "database unavailable"})

    do_HEAD = do_GET

    def _read_record(self, config: dict[str, str], path: str) -> None:
        try:
            record_id = unquote(path, errors="strict")
        except UnicodeDecodeError:
            self._json(400, {"error": "invalid record ID"})
            return
        if "\x00" in record_id:
            self._json(400, {"error": "invalid record ID"})
            return
        result = _query(config, _RECORD_QUERY, f"--set=record_id={record_id}")
        if result:
            self._json(200, json.loads(result))
        else:
            self._json(404, {"error": "record not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
