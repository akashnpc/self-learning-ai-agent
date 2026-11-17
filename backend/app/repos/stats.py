"""Aggregate statistics that feed back into the agent (tool hints) and the Insights page."""

import sqlite3
from typing import Any

from app.repos.common import rows

MIN_SAMPLES_FOR_HINT = 3


def tool_stats(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Per-tool reliability and the average user rating of tasks that used the tool."""
    return rows(
        conn.execute(
            """
            SELECT te.tool_name,
                   COUNT(*)                                             AS runs,
                   SUM(te.status = 'success')                           AS successes,
                   ROUND(AVG(te.duration_ms))                           AS avg_duration_ms,
                   (SELECT ROUND(AVG(f.rating), 2) FROM feedback f
                     WHERE f.task_id IN (SELECT DISTINCT task_id FROM tool_executions x
                                          WHERE x.tool_name = te.tool_name))  AS avg_rating,
                   (SELECT COUNT(*) FROM feedback f
                     WHERE f.task_id IN (SELECT DISTINCT task_id FROM tool_executions x
                                          WHERE x.tool_name = te.tool_name))  AS rated_tasks
            FROM tool_executions te
            GROUP BY te.tool_name
            ORDER BY runs DESC
            """
        )
    )


def tool_hints(conn: sqlite3.Connection) -> list[str]:
    """Plain-language tool-selection hints derived from past executions and ratings."""
    hints = []
    for s in tool_stats(conn):
        if s["runs"] < MIN_SAMPLES_FOR_HINT:
            continue
        rate = round(100 * s["successes"] / s["runs"])
        text = f"{s['tool_name']}: {s['runs']} past runs, {rate}% succeeded"
        if s["rated_tasks"] >= MIN_SAMPLES_FOR_HINT:
            text += f", tasks using it averaged {s['avg_rating']}/5 from users"
            if s["avg_rating"] < 3:
                text += " (users were often unhappy: double-check this tool's arguments or prefer another tool)"
        if rate < 60:
            text += " (unreliable: validate arguments carefully)"
        hints.append(text)
    return hints


def feedback_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    r = conn.execute(
        "SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg_rating FROM feedback"
    ).fetchone()
    dist = {str(i): 0 for i in range(1, 6)}
    for d in conn.execute("SELECT rating, COUNT(*) AS n FROM feedback GROUP BY rating"):
        dist[str(d["rating"])] = d["n"]
    t = conn.execute(
        "SELECT COUNT(*) AS total, SUM(status = 'completed') AS completed, SUM(status = 'failed') AS failed "
        "FROM tasks"
    ).fetchone()
    return {
        "feedback_count": r["n"],
        "average_rating": r["avg_rating"],
        "rating_distribution": dist,
        "tasks_total": t["total"],
        "tasks_completed": t["completed"] or 0,
        "tasks_failed": t["failed"] or 0,
    }
