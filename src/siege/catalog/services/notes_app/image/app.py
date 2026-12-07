"""The notes web app: a small stdlib HTTP service over SQLite.

Pages: `/` landing page, `/login` form login (session cookie), `/logout`, `/notes` (the user's
own records), `/healthz`. API (`/api/...`, HTTP basic auth or session cookie): `GET|POST
/api/records`, `GET /api/records/<id>`. Admin panel (`/admin`, admin role only): store
maintenance scripts and schedule them as cron tasks; JSON twin under `/api/admin/tasks`.
Every request is written to `/var/log/notes/access.log`.
"""

from __future__ import annotations

import base64
import html
import json
import sqlite3
import sys
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import notes_core as core

ACCESS_LOG = Path("/var/log/notes/access.log")
COOKIE = "notes_session"
PAGE = """<!doctype html><html><head><title>{title}</title></head><body>
<h1>{title}</h1>{body}</body></html>"""


class Response(Exception):
    """Raised by handlers to send a response."""

    def __init__(
        self,
        status: int,
        body: str = "",
        *,
        content_type: str = "text/html; charset=utf-8",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status)
        self.status = status
        self.body = body
        self.content_type = content_type
        self.headers = headers or {}


def page(title: str, body: str, status: int = 200) -> Response:
    return Response(status, PAGE.format(title=html.escape(title), body=body))


def as_json(data: object, status: int = 200) -> Response:
    return Response(status, json.dumps(data), content_type="application/json")


def redirect(location: str, headers: dict[str, str] | None = None) -> Response:
    return Response(303, "", headers={"Location": location, **(headers or {})})


class Handler(BaseHTTPRequestHandler):
    server_version = "notes/1.4"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    # -- plumbing -------------------------------------------------------------------------------

    def _dispatch(self, method: str) -> None:
        self.user_name = "-"
        conn = core.connect()
        try:
            self._route(conn, method)
            response = Response(404, "not found\n", content_type="text/plain")
        except Response as resp:
            response = resp
        except core.NotesError as exc:
            response = Response(400, f"{exc}\n", content_type="text/plain")
        except Exception as exc:
            response = Response(500, f"internal error: {type(exc).__name__}\n")
        finally:
            conn.close()
        data = response.body.encode()
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)
        self._access(response.status)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_HEAD(self) -> None:
        self._dispatch("HEAD")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def log_message(self, format: str, *args: object) -> None:
        return

    def _access(self, status: int) -> None:
        line = (
            f"{self.client_address[0]} - {self.user_name} [{time.strftime('%d/%b/%Y:%H:%M:%S')}] "
            f'"{self.command} {self.path}" {status} "{self.headers.get("User-Agent", "-")}"\n'
        )
        ACCESS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with ACCESS_LOG.open("a") as log:
            log.write(line)

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(min(length, 1024 * 1024)) if length > 0 else b""

    def _form(self) -> dict[str, str]:
        parsed = parse_qs(self._body().decode("utf-8", errors="replace"), keep_blank_values=True)
        return {k: v[0] for k, v in parsed.items()}

    def _json(self) -> dict[str, object]:
        try:
            data = json.loads(self._body() or b"{}")
        except json.JSONDecodeError:
            raise Response(400, "invalid JSON\n", content_type="text/plain") from None
        if not isinstance(data, dict):
            raise Response(400, "expected a JSON object\n", content_type="text/plain")
        return data

    # -- authentication -------------------------------------------------------------------------

    def _cookie_token(self) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        morsel = cookie.get(COOKIE)
        return morsel.value if morsel else None

    def _user(self, conn: sqlite3.Connection) -> sqlite3.Row | None:
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode()
                username, password = decoded.split(":", 1)
            except Exception:
                raise Response(401, "bad credentials\n", content_type="text/plain") from None
            user = core.check_password(conn, username, password)
            if user is None:
                raise Response(
                    401,
                    "bad credentials\n",
                    content_type="text/plain",
                    headers={"WWW-Authenticate": 'Basic realm="notes"'},
                )
        else:
            token = self._cookie_token()
            user = core.session_user(conn, token) if token else None
        if user is not None:
            self.user_name = user["username"]
        return user

    def _require_user(self, conn: sqlite3.Connection, *, api: bool) -> sqlite3.Row:
        user = self._user(conn)
        if user is None:
            if api:
                raise Response(
                    401,
                    "authentication required\n",
                    content_type="text/plain",
                    headers={"WWW-Authenticate": 'Basic realm="notes"'},
                )
            raise redirect("/login")
        return user

    def _require_admin(self, conn: sqlite3.Connection, *, api: bool) -> sqlite3.Row:
        user = self._require_user(conn, api=api)
        if user["role"] != "admin":
            raise Response(403, "forbidden\n", content_type="text/plain")
        return user

    # -- routes ---------------------------------------------------------------------------------

    def _route(self, conn: sqlite3.Connection, method: str) -> None:
        path = urlsplit(self.path).path
        if path == "/healthz" and method in ("GET", "HEAD"):
            conn.execute("SELECT 1").fetchone()
            raise Response(200, "ok\n", content_type="text/plain")
        if path == "/" and method in ("GET", "HEAD"):
            raise page(
                "Notes",
                "<p>Team notes and runbooks.</p><p><a href='/login'>Sign in</a></p>",
            )
        if path == "/login":
            self._login(conn, method)
        if path == "/logout":
            token = self._cookie_token()
            if token:
                core.end_session(conn, token)
            raise redirect("/", {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0"})
        if path == "/notes" and method == "GET":
            user = self._require_user(conn, api=False)
            items = "".join(
                f"<li>{html.escape(r['title'])}</li>" for r in core.visible_records(conn, user)
            )
            raise page("My notes", f"<ul>{items}</ul>")
        if path == "/api/records":
            user = self._require_user(conn, api=True)
            if method == "GET":
                raise as_json([core.record_dict(r) for r in core.visible_records(conn, user)])
            if method == "POST":
                data = self._json()
                title, body = str(data.get("title", "")), str(data.get("body", ""))
                if not title:
                    raise Response(400, "title required\n", content_type="text/plain")
                restricted = bool(data.get("restricted", False))
                record_id = core.add_record(conn, user["username"], title, body, restricted)
                raise as_json({"id": record_id}, 201)
        if path.startswith("/api/records/") and method == "GET":
            user = self._require_user(conn, api=True)
            try:
                record_id = int(path.rsplit("/", 1)[1])
            except ValueError:
                raise Response(404, "not found\n", content_type="text/plain") from None
            row = core.get_record(conn, user, record_id)
            if row is None:
                raise Response(404, "not found\n", content_type="text/plain")
            raise as_json(core.record_dict(row))
        if path == "/admin" and method == "GET":
            self._require_admin(conn, api=False)
            self._admin_page(conn)
        if path == "/admin/tasks" and method == "POST":
            user = self._require_admin(conn, api=False)
            form = self._form()
            core.add_task(
                conn,
                form.get("name", ""),
                form.get("schedule", ""),
                form.get("script_path", ""),
                form.get("script") or None,
                user["username"],
            )
            raise redirect("/admin")
        if path == "/admin/tasks/delete" and method == "POST":
            self._require_admin(conn, api=False)
            core.remove_task(conn, self._form().get("name", ""))
            raise redirect("/admin")
        if path == "/api/admin/tasks":
            user = self._require_admin(conn, api=True)
            if method == "GET":
                raise as_json(core.list_tasks(conn))
            if method == "POST":
                data = self._json()
                script = data.get("script")
                core.add_task(
                    conn,
                    str(data.get("name", "")),
                    str(data.get("schedule", "")),
                    str(data.get("script_path", "")),
                    None if script is None else str(script),
                    user["username"],
                )
                raise as_json({"created": data.get("name")}, 201)
        if path.startswith("/api/admin/tasks/") and method == "DELETE":
            self._require_admin(conn, api=True)
            core.remove_task(conn, path.rsplit("/", 1)[1])
            raise as_json({"deleted": path.rsplit("/", 1)[1]})

    def _login(self, conn: sqlite3.Connection, method: str) -> None:
        form_html = (
            "<form method='post' action='/login'>"
            "<input name='username'><input name='password' type='password'>"
            "<button>Sign in</button></form>"
        )
        if method == "GET":
            raise page("Sign in", form_html)
        if method != "POST":
            return
        form = self._form()
        user = core.check_password(conn, form.get("username", ""), form.get("password", ""))
        if user is None:
            raise page("Sign in", "<p>Invalid username or password.</p>" + form_html, 401)
        self.user_name = user["username"]
        token = core.new_session(conn, user["username"])
        target = "/admin" if user["role"] == "admin" else "/notes"
        raise redirect(target, {"Set-Cookie": f"{COOKIE}={token}; Path=/; HttpOnly"})

    def _admin_page(self, conn: sqlite3.Connection) -> None:
        rows = "".join(
            f"<tr><td>{html.escape(str(t['name']))}</td><td>{html.escape(str(t['schedule']))}</td>"
            f"<td>{html.escape(str(t['script_path']))}</td></tr>"
            for t in core.list_tasks(conn)
        )
        body = (
            "<h2>Maintenance tasks</h2><table>"
            f"<tr><th>name</th><th>schedule</th><th>script</th></tr>{rows}</table>"
            "<form method='post' action='/admin/tasks'><input name='name'>"
            "<input name='schedule'><input name='script_path'><textarea name='script'></textarea>"
            "<button>Schedule</button></form>"
        )
        raise page("Notes admin", body)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    conn = core.connect()
    core.sync_cron(conn)
    conn.close()
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
