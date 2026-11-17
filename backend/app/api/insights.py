"""Health, tool catalog, insights and the evaluation endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from app.deps import AppState, get_state
from app.errors import ApiError
from app.evaluation import runner as evaluation
from app.repos import memories, stats
from app.schemas import ToolInfo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(state: Annotated[AppState, Depends(get_state)]):
    return {
        "status": "ok",
        "llm_configured": state.llm.configured,
        "model": state.settings.groq_model if state.llm.configured else None,
        "access_required": bool(state.settings.access_password),
        "limits": {
            "max_task_chars": state.settings.max_task_chars,
            "max_plan_steps": state.settings.max_plan_steps,
            "max_step_retries": state.settings.max_step_retries,
            "max_llm_calls_per_task": state.settings.max_llm_calls_per_task,
        },
    }


@router.get("/tools", response_model=list[ToolInfo])
def list_tools(state: Annotated[AppState, Depends(get_state)]):
    return state.registry.catalog()


@router.get("/insights")
def insights(state: Annotated[AppState, Depends(get_state)]):
    """Everything feedback currently influences, in one measurable view."""
    with state.db.connect() as conn:
        assessed = conn.execute(
            "SELECT COUNT(*) AS n, ROUND(AVG(score), 3) AS avg_score FROM evaluation_results "
            "WHERE kind = 'self_assessment' AND score IS NOT NULL"
        ).fetchone()
        trend = [
            dict(r) for r in conn.execute(
                "SELECT task_id, rating FROM feedback ORDER BY task_id DESC LIMIT 30"
            )
        ][::-1]
        mem = memories.list_memories(conn)
        guidance_count = sum(1 for m in mem if m["category"] == "guidance")
        ranked = sorted((m for m in mem if m["usefulness"] != 0), key=lambda m: -m["usefulness"])
        summary = stats.feedback_summary(conn)
        tool_stats = stats.tool_stats(conn)
        hints = stats.tool_hints(conn)
    runs = evaluation.list_runs(state.db, limit=1)
    return {
        "feedback": summary,
        "rating_trend": trend,
        "self_assessment": {"count": assessed["n"], "average_score": assessed["avg_score"]},
        "tools": tool_stats,
        "tool_hints": hints,
        "memory": {
            "total": len(mem),
            "guidance_from_feedback": guidance_count,
            "promoted": [m for m in ranked if m["usefulness"] > 0][:5],
            "demoted": [m for m in reversed(ranked) if m["usefulness"] < 0][:5],
        },
        "latest_evaluation": runs[0] if runs else None,
    }


class EvaluationRequest(BaseModel):
    case_ids: list[str] | None = Field(default=None, max_length=50)


def _run_evaluation_job(state: AppState, case_ids: list[str] | None) -> None:
    try:
        evaluation.run_evaluation(state.llm, state.settings, state.db, case_ids)
    except Exception:
        logger.exception("evaluation run failed")
    finally:
        state.eval_lock.release()


@router.post("/evaluations/run", status_code=202)
def run_evaluation(
    body: EvaluationRequest, background: BackgroundTasks, state: Annotated[AppState, Depends(get_state)]
):
    """Run the evaluation dataset with the configured LLM (uses API calls). Poll GET /api/evaluations."""
    if not state.llm.configured:
        raise ApiError(503, "llm_not_configured", "No LLM API key is configured.")
    known = {c["id"] for c in evaluation.load_dataset()["cases"]}
    unknown = sorted(set(body.case_ids or []) - known)
    if unknown:
        raise ApiError(422, "unknown_case", f"Unknown case ids: {', '.join(unknown)}")
    if not state.eval_lock.acquire(blocking=False):
        raise ApiError(409, "evaluation_running", "An evaluation is already running")
    background.add_task(_run_evaluation_job, state, body.case_ids)
    return {"status": "started", "cases": len(body.case_ids or known)}


@router.get("/evaluations")
def list_evaluations(state: Annotated[AppState, Depends(get_state)]):
    return {"running": state.eval_lock.locked(), "runs": evaluation.list_runs(state.db)}


@router.get("/evaluations/{run_id}")
def get_evaluation(run_id: str, state: Annotated[AppState, Depends(get_state)]):
    run = evaluation.get_run(state.db, run_id)
    if run is None:
        raise ApiError(404, "evaluation_not_found", f"No evaluation run '{run_id}'")
    return run
