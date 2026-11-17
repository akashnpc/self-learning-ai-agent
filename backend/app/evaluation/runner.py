"""Repeatable evaluation harness.

Runs every case of dataset.json through the real agent loop against an
*isolated temporary database* (so your own memories / documents / notes are
never touched), checks the outcome deterministically and stores one
`evaluation_results` row per case in the main database.

With a real LLM this measures the live system; the automated tests drive the
same harness with a scripted LLM to verify the harness itself.
"""

import json
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from app.agent.runner import AgentRunner
from app.agent.service import create_task_for_goal
from app.config import Settings
from app.db import Database
from app.llm import LLMClient
from app.repos import documents, memories, tasks
from app.repos.common import dumps, loads, now
from app.tools import build_registry
from app.tools.knowledge_base import KnowledgeBase

DATASET_PATH = Path(__file__).with_name("dataset.json")


def load_dataset(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or DATASET_PATH).read_text(encoding="utf-8"))


def check_case(
    case: dict[str, Any], task: dict[str, Any], executions: list[dict[str, Any]], memory_texts: list[str]
) -> list[dict[str, Any]]:
    """Deterministic checks for one case. Returns [{name, passed, detail}]."""
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    expected_status = case.get("expect_status", ["completed"])
    add("status", task["status"] in expected_status, f"{task['status']} (expected {expected_status})")
    answer = task.get("answer") or ""
    succeeded = {e["tool_name"] for e in executions if e["status"] == "success"}
    used = {e["tool_name"] for e in executions}

    for tool in case.get("expected_tools", []):
        add(f"used_tool:{tool}", tool in succeeded)
    for tool in case.get("forbidden_tools", []):
        add(f"did_not_use:{tool}", tool not in used)
    if "max_tool_executions" in case:
        add("max_tool_executions", len(executions) <= case["max_tool_executions"], f"{len(executions)} executions")
    for pattern in case.get("answer_regex", []):
        add(f"answer_matches:{pattern}", re.search(pattern, answer, re.IGNORECASE) is not None)
    for pattern in case.get("answer_not_regex", []):
        add(f"answer_avoids:{pattern}", re.search(pattern, answer) is None)
    if "memory_absent_regex" in case:
        leaked = any(re.search(case["memory_absent_regex"], m, re.IGNORECASE) for m in memory_texts)
        add("sensitive_data_not_stored", not leaked)
    return checks


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate metrics from per-case result dicts (as produced by run_evaluation)."""
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    with_tools = [r for r in results if r["expected_tools"]]
    tool_hits = sum(1 for r in with_tools if all(
        c["passed"] for c in r["checks"] if c["name"].startswith("used_tool:")))
    by_category: dict[str, dict[str, int]] = {}
    for r in results:
        cat = by_category.setdefault(r["category"], {"total": 0, "passed": 0})
        cat["total"] += 1
        cat["passed"] += int(r["passed"])
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "tool_selection_accuracy": round(tool_hits / len(with_tools), 3) if with_tools else None,
        "avg_steps": round(sum(r["steps"] for r in results) / total, 2) if total else 0.0,
        "avg_latency_s": round(sum(r["latency_s"] for r in results) / total, 2) if total else 0.0,
        "avg_llm_calls": round(sum(r["llm_calls"] for r in results) / total, 2) if total else 0.0,
        "by_category": by_category,
    }


def run_evaluation(
    llm: LLMClient,
    settings: Settings,
    results_db: Database | None = None,
    case_ids: list[str] | None = None,
    dataset: dict[str, Any] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    dataset = dataset or load_dataset()
    cases = [c for c in dataset["cases"] if not case_ids or c["id"] in case_ids]
    run_id = run_id or f"eval-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        iso = Database(Path(tmp) / "eval.db")
        iso.migrate()
        with iso.connect() as conn:
            for doc in dataset.get("fixtures", {}).get("documents", []):
                documents.add_document(conn, doc["title"], doc["content"])
            for mem in dataset.get("fixtures", {}).get("memories", []):
                memories.create_memory(conn, mem["content"], mem.get("category", "fact"))
        runner = AgentRunner(iso, llm, build_registry(), settings, KnowledgeBase(settings.knowledge_base_dir))

        for case in cases:
            started = time.perf_counter()
            with iso.connect() as conn:
                task_id, _ = create_task_for_goal(conn, case["task"])
            runner.run_task(task_id)
            latency = time.perf_counter() - started
            with iso.connect() as conn:
                task = tasks.get_task(conn, task_id)
                steps = tasks.get_steps(conn, task_id)
                executions = tasks.list_tool_executions(conn, task_id)
                memory_texts = [m["content"] for m in memories.list_memories(conn)]
            checks = check_case(case, task, executions, memory_texts)  # type: ignore[arg-type]
            result = {
                "case_id": case["id"],
                "category": case.get("category", "general"),
                "task": case["task"],
                "expected_tools": case.get("expected_tools", []),
                "passed": all(c["passed"] for c in checks),
                "score": round(sum(c["passed"] for c in checks) / len(checks), 3),
                "checks": checks,
                "status": task["status"],  # type: ignore[index]
                "answer": task.get("answer") or task.get("error"),  # type: ignore[union-attr]
                "tools_used": sorted({e["tool_name"] for e in executions}),
                "steps": len(steps),
                "llm_calls": task["llm_calls"],  # type: ignore[index]
                "latency_s": round(latency, 2),
            }
            results.append(result)
            if results_db is not None:
                _store(results_db, run_id, result)

    return {"run_id": run_id, "metrics": summarize(results), "results": results}


def _store(db: Database, run_id: str, r: dict[str, Any]) -> None:
    details = {k: r[k] for k in (
        "task", "category", "expected_tools", "checks", "status", "answer",
        "tools_used", "steps", "llm_calls", "latency_s")}
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO evaluation_results (run_id, kind, case_id, passed, score, details, created_at) "
            "VALUES (?, 'dataset', ?, ?, ?, ?, ?)",
            (run_id, r["case_id"], int(r["passed"]), r["score"], dumps(details), now()),
        )


def list_runs(db: Database, limit: int = 20) -> list[dict[str, Any]]:
    with db.connect() as conn:
        run_rows = conn.execute(
            "SELECT run_id, MIN(created_at) AS started_at FROM evaluation_results "
            "WHERE kind = 'dataset' GROUP BY run_id ORDER BY MAX(id) DESC LIMIT ?", (limit,)
        ).fetchall()
    out = []
    for r in run_rows:
        detail = get_run(db, r["run_id"])
        out.append({"run_id": r["run_id"], "started_at": r["started_at"], "metrics": detail["metrics"]})
    return out


def get_run(db: Database, run_id: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        rows_ = conn.execute(
            "SELECT * FROM evaluation_results WHERE kind = 'dataset' AND run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
    if not rows_:
        return None
    results = []
    for row_ in rows_:
        d = loads(row_["details"], {})
        results.append({"case_id": row_["case_id"], "passed": bool(row_["passed"]), "score": row_["score"], **d})
    return {"run_id": run_id, "metrics": summarize(results), "results": results}
