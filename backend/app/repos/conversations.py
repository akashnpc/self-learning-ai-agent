"""Conversations and messages (short-term context; separate from saved memory)."""

import sqlite3
from typing import Any

from app.repos.common import now, row, rows


def create_conversation(conn: sqlite3.Connection, title: str) -> int:
    ts = now()
    cur = conn.execute(
        "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)",
        (title[:80], ts, ts),
    )
    return int(cur.lastrowid)


def get_conversation(conn: sqlite3.Connection, conversation_id: int) -> dict[str, Any] | None:
    return row(conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone())


def list_conversations(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count "
            "FROM conversations c ORDER BY c.updated_at DESC, c.id DESC LIMIT ?",
            (limit,),
        )
    )


def delete_conversation(conn: sqlite3.Connection, conversation_id: int) -> bool:
    cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return cur.rowcount > 0


def add_message(
    conn: sqlite3.Connection,
    conversation_id: int,
    role: str,
    content: str,
    task_id: int | None = None,
) -> int:
    ts = now()
    cur = conn.execute(
        "INSERT INTO messages (conversation_id, task_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
        (conversation_id, task_id, role, content, ts),
    )
    conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (ts, conversation_id))
    return int(cur.lastrowid)


def list_messages(conn: sqlite3.Connection, conversation_id: int) -> list[dict[str, Any]]:
    return rows(
        conn.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,))
    )


def recent_messages(
    conn: sqlite3.Connection, conversation_id: int, before_task_id: int, limit: int = 6
) -> list[dict[str, Any]]:
    """The last few messages from earlier tasks in this conversation (short-term context)."""
    found = rows(
        conn.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? "
            "AND (task_id IS NULL OR task_id < ?) ORDER BY id DESC LIMIT ?",
            (conversation_id, before_task_id, limit),
        )
    )
    return list(reversed(found))
