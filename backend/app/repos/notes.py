"""Notes and to-do items managed through the `notes` tool and the REST API."""

import sqlite3
from typing import Any

from app.repos.common import now, row, rows


def add_item(conn: sqlite3.Connection, kind: str, title: str, content: str = "") -> dict[str, Any]:
    ts = now()
    cur = conn.execute(
        "INSERT INTO notes (kind, title, content, done, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
        (kind, title, content, ts, ts),
    )
    return get_item(conn, int(cur.lastrowid))  # type: ignore[return-value]


def get_item(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    r = row(conn.execute("SELECT * FROM notes WHERE id = ?", (item_id,)).fetchone())
    if r:
        r["done"] = bool(r["done"])
    return r


def list_items(
    conn: sqlite3.Connection, kind: str | None = None, include_done: bool = True
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if not include_done:
        clauses.append("done = 0")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    items = rows(conn.execute(f"SELECT * FROM notes {where} ORDER BY id DESC", params))
    for item in items:
        item["done"] = bool(item["done"])
    return items


def complete_todo(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        "UPDATE notes SET done = 1, updated_at = ? WHERE id = ? AND kind = 'todo'", (now(), item_id)
    )
    return get_item(conn, item_id) if cur.rowcount else None


def delete_item(conn: sqlite3.Connection, item_id: int) -> bool:
    return conn.execute("DELETE FROM notes WHERE id = ?", (item_id,)).rowcount > 0
