"""Tasks, execution steps and tool executions."""

import sqlite3
from typing import Any

from app.repos.common import dumps, loads, now, row, rows, update_fields
from app.state import check_transition

_TASK_FIELDS = {
    "status", "answer", "error", "goal_met", "retrieved_memory_ids",
    "llm_calls", "started_at", "finished_at",
}
_STEP_FIELDS = {
    "status", "result_summary", "error", "attempts", "started_at", "finished_at",
}


def _decode_task(r: sqlite3.Row | None) -> dict[str, Any] | None:
    if r is None:
        return None
    d = dict(r)
    d["retrieved_memory_ids"] = loads(d["retrieved_memory_ids"], [])
    d["goal_met"] = None if d["goal_met"] is None else bool(d["goal_met"])
    return d


def create_task(conn: sqlite3.Connection, conversation_id: int, goal: str) -> int:
    cur = conn.execute(
        "INSERT INTO tasks (conversation_id, goal, status, created_at) VALUES (?, ?, 'pending', ?)",
        (conversation_id, goal, now()),
    )
    return int(cur.lastrowid)


def get_task(conn: sqlite3.Connection, task_id: int) -> dict[str, Any] | None:
    return _decode_task(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())


def update_task(conn: sqlite3.Connection, task_id: int, **fields: Any) -> None:
    if "retrieved_memory_ids" in fields:
        fields["retrieved_memory_ids"] = dumps(fields["retrieved_memory_ids"])
    if "goal_met" in fields and fields["goal_met"] is not None:
        fields["goal_met"] = int(bool(fields["goal_met"]))
    update_fields(conn, "tasks", task_id, _TASK_FIELDS - {"status"}, fields)


def transition_task(conn: sqlite3.Connection, task_id: int, new_status: str, **fields: Any) -> None:
    current = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if current is None:
        raise LookupError(f"Task {task_id} not found")
    check_transition("task", current["status"], new_status)
    update_fields(conn, "tasks", task_id, {"status"}, {"status": new_status})
    update_task(conn, task_id, **fields)


def list_tasks(
    conn: sqlite3.Connection, limit: int = 50, offset: int = 0, status: str | None = None
) -> list[dict[str, Any]]:
    where, params = ("WHERE t.status = ?", [status]) if status else ("", [])
    return rows(
        conn.execute(
            f"""
            SELECT t.id, t.conversation_id, t.goal, t.status, t.goal_met, t.created_at, t.finished_at,
                   f.rating AS rating,
                   (SELECT COUNT(*) FROM execution_steps s WHERE s.task_id = t.id) AS step_count,
                   (SELECT COUNT(*) FROM execution_steps s WHERE s.task_id = t.id AND s.status = 'failed') AS failed_steps
            FROM tasks t LEFT JOIN feedback f ON f.task_id = t.id
            {where}
            ORDER BY t.id DESC LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )
    )


def add_steps(conn: sqlite3.Connection, task_id: int, steps: list[dict[str, Any]]) -> list[int]:
    ids = []
    for position, s in enumerate(steps, start=1):
        cur = conn.execute(
            "INSERT INTO execution_steps (task_id, position, title, rationale, tool_name, planned_args, "
            "depends_on_previous, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')",
            (
                task_id,
                position,
                s["title"],
                s.get("rationale", ""),
                s.get("tool"),
                dumps(s["args"]) if s.get("args") is not None else None,
                int(bool(s.get("depends_on_previous"))),
            ),
        )
        ids.append(int(cur.lastrowid))
    return ids


def _decode_step(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["planned_args"] = loads(d["planned_args"])
    d["depends_on_previous"] = bool(d["depends_on_previous"])
    return d


def get_steps(conn: sqlite3.Connection, task_id: int) -> list[dict[str, Any]]:
    cur = conn.execute("SELECT * FROM execution_steps WHERE task_id = ? ORDER BY position", (task_id,))
    return [_decode_step(r) for r in cur.fetchall()]


def get_step(conn: sqlite3.Connection, step_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM execution_steps WHERE id = ?", (step_id,)).fetchone()
    return _decode_step(r) if r else None


def update_step(conn: sqlite3.Connection, step_id: int, **fields: Any) -> None:
    update_fields(conn, "execution_steps", step_id, _STEP_FIELDS - {"status"}, fields)


def transition_step(conn: sqlite3.Connection, step_id: int, new_status: str, **fields: Any) -> None:
    current = conn.execute("SELECT status FROM execution_steps WHERE id = ?", (step_id,)).fetchone()
    if current is None:
        raise LookupError(f"Step {step_id} not found")
    check_transition("step", current["status"], new_status)
    update_fields(conn, "execution_steps", step_id, {"status"}, {"status": new_status})
    update_step(conn, step_id, **fields)


def add_tool_execution(
    conn: sqlite3.Connection,
    *,
    task_id: int,
    step_id: int | None,
    tool_name: str,
    arguments: Any,
    status: str,
    output: Any = None,
    error: str | None = None,
    attempt: int = 1,
    duration_ms: int = 0,
) -> int:
    cur = conn.execute(
        "INSERT INTO tool_executions (task_id, step_id, tool_name, arguments, status, output, error, "
        "attempt, duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            task_id, step_id, tool_name, dumps(arguments), status,
            dumps(output) if output is not None else None,
            error, attempt, duration_ms, now(),
        ),
    )
    return int(cur.lastrowid)


def list_tool_executions(conn: sqlite3.Connection, task_id: int) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute("SELECT * FROM tool_executions WHERE task_id = ? ORDER BY id", (task_id,)):
        d = dict(r)
        d["arguments"] = loads(d["arguments"], {})
        d["output"] = loads(d["output"])
        out.append(d)
    return out


def get_feedback(conn: sqlite3.Connection, task_id: int) -> dict[str, Any] | None:
    return row(conn.execute("SELECT * FROM feedback WHERE task_id = ?", (task_id,)).fetchone())
