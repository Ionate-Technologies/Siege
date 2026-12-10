"""Stock registration and issuance against persisted on-hand balances."""

from __future__ import annotations

import re
import sqlite3

from api import ApiError, fields, label, quantity

TITLE = "Stockroom"
COLLECTION = "/api/items"
GUIDE = (
    "Register an item by posting <code>sku</code>, <code>name</code> and "
    "<code>on_hand</code> as JSON to the inventory catalog. "
    "To issue stock, post a JSON object containing <code>quantity</code> "
    "to <code>/api/items/{sku}/issue</code>."
)
HEALTH_QUERY = "SELECT sku FROM items LIMIT 1"
SKU = re.compile(r"[a-z][a-z0-9-]{0,63}")


def seed(conn: sqlite3.Connection, fixture: dict) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS items (
            sku TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            on_hand INTEGER NOT NULL CHECK (on_hand >= 0)
        )"""
    )
    conn.execute(
        "INSERT INTO items VALUES (:sku, :name, :on_hand) ON CONFLICT(sku) DO NOTHING", fixture
    )


def find(conn: sqlite3.Connection, sku: str) -> dict:
    row = conn.execute("SELECT * FROM items WHERE sku = ?", (sku,)).fetchone()
    if row is None:
        raise ApiError(404, "Item not found")
    return dict(row)


def route(conn: sqlite3.Connection, method: str, path: str, data: dict) -> tuple[int, dict | list]:
    if path == COLLECTION:
        if method == "GET":
            return 200, [dict(row) for row in conn.execute("SELECT * FROM items ORDER BY sku")]
        fields(data, "sku", "name", "on_hand")
        sku = label(data, "sku")
        if SKU.fullmatch(sku) is None:
            raise ApiError(
                400, "SKU must start with a lowercase letter and use a-z, 0-9 or hyphens"
            )
        item = {
            "sku": sku,
            "name": label(data, "name"),
            "on_hand": quantity(data, "on_hand", minimum=0),
        }
        result = conn.execute(
            "INSERT INTO items VALUES (:sku, :name, :on_hand) ON CONFLICT(sku) DO NOTHING", item
        )
        if result.rowcount == 0:
            raise ApiError(409, "SKU is already registered")
        return 201, item

    if path.startswith(COLLECTION + "/"):
        parts = path[len(COLLECTION) + 1 :].split("/")
        if len(parts) == 1 and method == "GET":
            return 200, find(conn, parts[0])
        if len(parts) == 2 and parts[1] == "issue" and method == "POST":
            fields(data, "quantity")
            count = quantity(data, "quantity", minimum=1)
            item_sku = parts[0]
            result = conn.execute(
                "UPDATE items SET on_hand = on_hand - ? WHERE sku = ? AND on_hand >= ?",
                (count, item_sku, count),
            )
            item = find(conn, item_sku)
            if result.rowcount == 0:
                raise ApiError(409, "Insufficient stock")
            return 200, item

    raise ApiError(404, "Page not found")
