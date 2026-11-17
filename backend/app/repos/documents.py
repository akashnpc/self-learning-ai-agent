"""User-provided documents, stored in chunks and searched with BM25."""

import sqlite3
from typing import Any

from app.repos.common import now, row, rows
from app.text import BM25, chunk_text, tokenize

MAX_DOCUMENT_CHARS = 100_000


def add_document(conn: sqlite3.Connection, title: str, content: str) -> dict[str, Any]:
    title, content = title.strip(), content.strip()
    if not title or not content:
        raise ValueError("Document title and content must not be empty")
    if len(content) > MAX_DOCUMENT_CHARS:
        raise ValueError(f"Document is too large (max {MAX_DOCUMENT_CHARS} characters)")
    cur = conn.execute(
        "INSERT INTO documents (title, content, created_at) VALUES (?, ?, ?)", (title, content, now())
    )
    doc_id = int(cur.lastrowid)
    for position, chunk in enumerate(chunk_text(content)):
        conn.execute(
            "INSERT INTO document_chunks (document_id, position, content) VALUES (?, ?, ?)",
            (doc_id, position, chunk),
        )
    return get_document(conn, doc_id)  # type: ignore[return-value]


def get_document(conn: sqlite3.Connection, doc_id: int) -> dict[str, Any] | None:
    return row(
        conn.execute(
            "SELECT d.id, d.title, d.created_at, length(d.content) AS char_count, "
            "(SELECT COUNT(*) FROM document_chunks c WHERE c.document_id = d.id) AS chunk_count "
            "FROM documents d WHERE d.id = ?",
            (doc_id,),
        ).fetchone()
    )


def list_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            "SELECT d.id, d.title, d.created_at, length(d.content) AS char_count, "
            "(SELECT COUNT(*) FROM document_chunks c WHERE c.document_id = d.id) AS chunk_count "
            "FROM documents d ORDER BY d.id DESC"
        )
    )


def delete_document(conn: sqlite3.Connection, doc_id: int) -> bool:
    return conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,)).rowcount > 0


def search(conn: sqlite3.Connection, query: str, limit: int = 3) -> list[dict[str, Any]]:
    chunks = rows(
        conn.execute(
            "SELECT c.id AS chunk_id, c.document_id, d.title, c.content "
            "FROM document_chunks c JOIN documents d ON d.id = c.document_id"
        )
    )
    if not chunks:
        return []
    # Include the title so queries that name a document still match its chunks.
    index = BM25([tokenize(f"{c['title']} {c['content']}") for c in chunks])
    scores = index.scores(tokenize(query))
    hits = [
        {
            "document_id": c["document_id"],
            "title": c["title"],
            "snippet": c["content"][:600],
            "score": round(s, 3),
        }
        for c, s in zip(chunks, scores)
        if s > 0
    ]
    hits.sort(key=lambda h: -h["score"])
    return hits[:limit]
