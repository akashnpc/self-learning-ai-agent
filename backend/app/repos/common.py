"""Shared helpers for the repository modules."""

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def rows(cur: sqlite3.Cursor) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def loads(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def update_fields(
    conn: sqlite3.Connection, table: str, row_id: int, allowed: set[str], fields: dict[str, Any]
) -> None:
    """UPDATE `table` for the given id; column names are checked against a whitelist."""
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Cannot update unknown columns: {sorted(unknown)}")
    if not fields:
        return
    assignments = ", ".join(f"{col} = ?" for col in fields)
    conn.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*fields.values(), row_id))
