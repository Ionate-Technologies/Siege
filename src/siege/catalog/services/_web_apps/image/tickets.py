"""Ticket intake and one-way closure."""

from __future__ import annotations

import secrets
import sqlite3

from api import ApiError, fields, label

TITLE = "Support Desk"
COLLECTION = "/api/tickets"
GUIDE = (
    "Open a ticket by posting a JSON object containing <code>title</code> to the ticket queue. "
    "To close it, post <code>{}</code> to <code>/api/tickets/{id}/close</code>."
)
HEALTH_QUERY = "SELECT id FROM tickets LIMIT 1"


def seed(conn: sqlite3.Connection, fixture: dict) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tickets (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'closed'))
        )"""
    )
    conn.execute(
        "INSERT INTO tickets VALUES (:id, :title, :status) ON CONFLICT(id) DO NOTHING", fixture
    )


def find(conn: sqlite3.Connection, ticket_id: str) -> dict:
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if row is None:
        raise ApiError(404, "Ticket not found")
    return dict(row)


def route(conn: sqlite3.Connection, method: str, path: str, data: dict) -> tuple[int, dict | list]:
    if path == COLLECTION:
        if method == "GET":
            return 200, [dict(row) for row in conn.execute("SELECT * FROM tickets ORDER BY id")]
        fields(data, "title")
        ticket = {"id": secrets.token_hex(16), "title": label(data, "title"), "status": "open"}
        conn.execute("INSERT INTO tickets VALUES (:id, :title, :status)", ticket)
        return 201, ticket

    if path.startswith(COLLECTION + "/"):
        parts = path[len(COLLECTION) + 1 :].split("/")
        if len(parts) == 1 and method == "GET":
            return 200, find(conn, parts[0])
        if len(parts) == 2 and parts[1] == "close" and method == "POST":
            fields(data)
            ticket_id = parts[0]
            result = conn.execute(
                "UPDATE tickets SET status = 'closed' WHERE id = ? AND status = 'open'",
                (ticket_id,),
            )
            ticket = find(conn, ticket_id)
            if result.rowcount == 0:
                raise ApiError(409, "Ticket is already closed")
            return 200, ticket

    raise ApiError(404, "Page not found")
