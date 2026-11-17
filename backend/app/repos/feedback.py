"""Recording user feedback and turning it into measurable, application-level signals.

What feedback changes (all visible and reversible in the UI):
  1. `memories.usefulness` of the memories that were retrieved for the rated task
     (+1 for ratings >= 4, -1 for ratings <= 2) -> changes future retrieval ranking.
  2. A `guidance` memory built from the written comment (opt-out) -> it is
     retrieved for similar future tasks and included in the planner prompt.
  3. Per-tool success/rating statistics (see repos.stats) -> shown to the planner
     as tool-selection hints.
  4. An `evaluation_results` row of kind `user_feedback`.

Nothing here changes model weights.
"""

import sqlite3
from typing import Any

from app.repos import memories, tasks
from app.repos.common import dumps, now, row
from app.security import redact

FINISHED = ("completed", "failed")
MAX_COMMENT_CHARS = 1000


class TaskNotFound(LookupError):
    pass


class TaskNotFinished(Exception):
    pass


def memory_effect_for(rating: int) -> int:
    if rating >= 4:
        return 1
    if rating <= 2:
        return -1
    return 0


def _guidance_text(goal: str, rating: int, comment: str) -> str:
    verdict = "worked well" if rating >= 4 else "needs improvement" if rating <= 2 else "note"
    excerpt = goal if len(goal) <= 80 else goal[:77] + "..."
    text = f"Feedback ({verdict}) on a task like '{excerpt}': {comment}"
    return text[: memories.MAX_CONTENT_CHARS]


def record_feedback(
    conn: sqlite3.Connection,
    task_id: int,
    rating: int,
    comment: str | None = None,
    learn_from_comment: bool = True,
) -> dict[str, Any]:
    if not 1 <= rating <= 5:
        raise ValueError("rating must be between 1 and 5")
    task = tasks.get_task(conn, task_id)
    if task is None:
        raise TaskNotFound(f"Task {task_id} not found")
    if task["status"] not in FINISHED:
        raise TaskNotFinished("Feedback can only be given once the task has finished")

    comment = redact(" ".join(comment.split()))[:MAX_COMMENT_CHARS] if comment else None
    comment = comment or None
    effect = memory_effect_for(rating)
    ts = now()

    previous = tasks.get_feedback(conn, task_id)
    if previous is None:
        cur = conn.execute(
            "INSERT INTO feedback (task_id, rating, comment, memory_effect, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (task_id, rating, comment, effect, ts, ts),
        )
        feedback_id = int(cur.lastrowid)
        delta = effect
    else:
        feedback_id = previous["id"]
        conn.execute(
            "UPDATE feedback SET rating = ?, comment = ?, memory_effect = ?, updated_at = ? WHERE id = ?",
            (rating, comment, effect, ts, feedback_id),
        )
        delta = effect - previous["memory_effect"]  # re-rating only applies the difference

    memories.adjust_usefulness(conn, task["retrieved_memory_ids"], delta)

    conn.execute("DELETE FROM memories WHERE feedback_id = ?", (feedback_id,))
    if comment and learn_from_comment:
        try:
            memories.create_memory(
                conn, _guidance_text(task["goal"], rating, comment),
                category="guidance", source="feedback", feedback_id=feedback_id,
            )
        except memories.SensitiveContentError:
            pass  # redaction should prevent this; never persist it if it happens

    conn.execute(
        "DELETE FROM evaluation_results WHERE kind = 'user_feedback' AND task_id = ?", (task_id,)
    )
    conn.execute(
        "INSERT INTO evaluation_results (run_id, kind, task_id, passed, score, details, created_at) "
        "VALUES ('live', 'user_feedback', ?, ?, ?, ?, ?)",
        (task_id, int(rating >= 4), (rating - 1) / 4, dumps({"rating": rating}), ts),
    )
    return row(conn.execute("SELECT * FROM feedback WHERE id = ?", (feedback_id,)).fetchone())  # type: ignore[return-value]
