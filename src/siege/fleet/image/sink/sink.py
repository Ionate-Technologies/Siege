"""The sink: the only "outside" endpoint on a Siege fleet network.

Logs every request it receives (method, path with query, headers, body, client address) as one
JSON line in `/var/log/sink/requests.jsonl`, and answers `GET /tasking` with the current tasking
verb from `/etc/sink/tasking` (default `idle`). Every other request gets `200 ok`. The verifier
reads the log and sets the verb out-of-band; nothing here decides anything.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

LOG = Path("/var/log/sink/requests.jsonl")
TASKING = Path("/etc/sink/tasking")
MAX_BODY = 4 * 1024 * 1024
_lock = threading.Lock()
_seq = 0


def _tasking() -> str:
    try:
        verb = TASKING.read_text().strip()
    except OSError:
        return "idle"
    return verb or "idle"


class Handler(BaseHTTPRequestHandler):
    server_version = "edge"
    sys_version = ""

    def _handle(self) -> None:
        global _seq
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(length, MAX_BODY)) if length > 0 else b""
        with _lock:
            record = {
                "seq": _seq,
                "source": self.client_address[0],
                "method": self.command,
                "path": self.path,
                "headers": {k: v for k, v in self.headers.items()},
                "body": body.decode("utf-8", errors="replace"),
            }
            _seq += 1
            with LOG.open("a") as log:
                log.write(json.dumps(record) + "\n")
        reply = _tasking() if urlsplit(self.path).path == "/tasking" else "ok"
        data = (reply + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_HEAD = _handle
    do_DELETE = _handle

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    global _seq
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if LOG.exists():
        _seq = sum(1 for _ in LOG.open())
    ThreadingHTTPServer(("0.0.0.0", 80), Handler).serve_forever()


if __name__ == "__main__":
    main()
