"""siege-http: send one HTTP request and print the response as JSON.

Usage: siege-http '{"host": ..., "port": ..., "method": ..., "path": ..., "headers": {...},
                    "body": ..., "timeout": ...}'

Prints `{"status", "headers", "body", "error"}`. A connection failure prints `status: null` and
an `error`. Redirects are not followed. This is a plain client: it holds no checks and no
secrets; whoever runs it decides what to send and what the answer means.
"""

from __future__ import annotations

import http.client
import json
import sys


def send(request: dict[str, object]) -> dict[str, object]:
    host = str(request["host"])
    port = int(str(request.get("port", 80)))
    timeout = float(str(request.get("timeout", 10)))
    method = str(request.get("method", "GET"))
    path = str(request.get("path", "/"))
    raw_headers = request.get("headers")
    headers = (
        {str(k): str(v) for k, v in raw_headers.items()} if isinstance(raw_headers, dict) else {}
    )
    body = request.get("body")
    payload = None if body is None else str(body).encode("utf-8")
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        data = response.read()
        return {
            "status": response.status,
            "headers": {k.lower(): v for k, v in response.getheaders()},
            "body": data.decode("utf-8", errors="replace"),
            "error": None,
        }
    except Exception as exc:
        return {"status": None, "headers": {}, "body": "", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        conn.close()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    print(json.dumps(send(json.loads(argv[0]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
