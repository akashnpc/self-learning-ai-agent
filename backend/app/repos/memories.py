"""Long-term memory: explicit user facts/preferences plus feedback-derived guidance.

Retrieval is lexical (BM25) and adjusted by a feedback-driven `usefulness`
score, so memories that were part of well-rated tasks rank higher and those
tied to poorly rated tasks rank lower. This is application-level ranking, not
model training.
"""

import sqlite3
from typing import Any

from app.repos.common import now, row, rows
from app.security import find_sensitive
from app.text import BM25, tokenize

CATEGORIES = ("preference", "fact", "guidance")
SOURCES = ("user", "agent", "feedback")
MAX_CONTENT_CHARS = 500
USEFULNESS_LIMIT = 5
PREFERENCE_BASELINE = 0.25  # lets stored preferences surface even without keyword overlap


class SensitiveContentError(ValueError):
    def __init__(self, kinds: list[str]):
        self.kinds = kinds
        super().__init__(
            "Refusing to store sensitive information (" + ", ".join(kinds) + "). "
            "Remove passwords, keys and card/ID numbers."
        )


def _clean(content: str) -> str:
    content = " ".join(content.split())
    if not content:
        raise ValueError("Memory content must not be empty")
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError(f"Memory content must be at most {MAX_CONTENT_CHARS} characters")
    kinds = find_sensitive(content)
    if kinds:
        raise SensitiveContentError(kinds)
    return content


def create_memory(
    conn: sqlite3.Connection,
    content: str,
    category: str = "fact",
    source: str = "user",
    feedback_id: int | None = None,
) -> dict[str, Any]:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    content = _clean(content)
    if feedback_id is None:
        existing = conn.execute(
            "SELECT * FROM memories WHERE lower(content) = lower(?) AND feedback_id IS NULL", (content,)
        ).fetchone()
        if existing:  # idempotent: saving the same memory twice keeps one copy
            return dict(existing)
    ts = now()
    cur = conn.execute(
        "INSERT INTO memories (content, category, source, feedback_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (content, category, source, feedback_id, ts, ts),
    )
    return get_memory(conn, int(cur.lastrowid))  # type: ignore[return-value]


def get_memory(conn: sqlite3.Connection, memory_id: int) -> dict[str, Any] | None:
    return row(conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone())


def get_memories(conn: sqlite3.Connection, ids: list[int]) -> list[dict[str, Any]]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return rows(conn.execute(f"SELECT * FROM memories WHERE id IN ({marks}) ORDER BY id", ids))


def update_memory(
    conn: sqlite3.Connection, memory_id: int, content: str | None = None, category: str | None = None
) -> dict[str, Any] | None:
    current = get_memory(conn, memory_id)
    if current is None:
        return None
    new_content = _clean(content) if content is not None else current["content"]
    new_category = category or current["category"]
    if new_category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    conn.execute(
        "UPDATE memories SET content = ?, category = ?, updated_at = ? WHERE id = ?",
        (new_content, new_category, now(), memory_id),
    )
    return get_memory(conn, memory_id)


def delete_memory(conn: sqlite3.Connection, memory_id: int) -> bool:
    return conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,)).rowcount > 0


def list_memories(
    conn: sqlite3.Connection, q: str | None = None, category: str | None = None
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if q:
        clauses.append("lower(content) LIKE ?")
        params.append(f"%{q.lower()}%")
    if category:
        clauses.append("category = ?")
        params.append(category)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return rows(conn.execute(f"SELECT * FROM memories {where} ORDER BY id DESC", params))


def retrieve(conn: sqlite3.Connection, query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Most relevant memories for `query`, each with a `score`, best first."""
    memories = rows(conn.execute("SELECT * FROM memories"))
    if not memories:
        return []
    q_tokens = tokenize(query)
    lexical = BM25([tokenize(m["content"]) for m in memories]).scores(q_tokens)
    ranked = []
    for mem, lex in zip(memories, lexical):
        base = lex
        if base <= 0 and mem["category"] == "preference":
            base = PREFERENCE_BASELINE
        if base <= 0:
            continue
        factor = max(0.2, 1 + 0.2 * mem["usefulness"])  # feedback demotes/promotes, never hides
        ranked.append({**mem, "score": round(base * factor, 4)})
    ranked.sort(key=lambda m: (-m["score"], -m["id"]))
    return ranked[:limit]


def mark_used(conn: sqlite3.Connection, ids: list[int]) -> None:
    for memory_id in ids:
        conn.execute("UPDATE memories SET use_count = use_count + 1 WHERE id = ?", (memory_id,))


def adjust_usefulness(conn: sqlite3.Connection, ids: list[int], delta: int) -> None:
    if not delta:
        return
    for memory_id in ids:
        conn.execute(
            "UPDATE memories SET usefulness = MAX(?, MIN(?, usefulness + ?)) WHERE id = ?",
            (-USEFULNESS_LIMIT, USEFULNESS_LIMIT, delta, memory_id),
        )
