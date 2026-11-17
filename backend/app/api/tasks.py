"""Task execution and feedback endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.agent.service import ConversationNotFound, create_task_for_goal
from app.deps import AppState, get_state
from app.errors import ApiError
from app.repos import feedback as feedback_repo
from app.repos import memories, tasks
from app.repos.common import loads
from app.schemas import FeedbackIn, FeedbackOut, TaskCreate, TaskDetail, TaskSummary

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def build_task_detail(conn, task_id: int) -> dict | None:
    task = tasks.get_task(conn, task_id)
    if task is None:
        return None
    assessment = conn.execute(
        "SELECT passed, score, details FROM evaluation_results "
        "WHERE kind = 'self_assessment' AND task_id = ? ORDER BY id DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    return {
        **task,
        "steps": tasks.get_steps(conn, task_id),
        "tool_executions": tasks.list_tool_executions(conn, task_id),
        "memories_used": memories.get_memories(conn, task["retrieved_memory_ids"]),
        "feedback": tasks.get_feedback(conn, task_id),
        "self_assessment": None if assessment is None else {
            "goal_met": None if assessment["passed"] is None else bool(assessment["passed"]),
            "score": assessment["score"],
            "rationale": (loads(assessment["details"], {}) or {}).get("rationale"),
        },
    }


@router.post("", response_model=TaskDetail, status_code=202)
def create_task(
    body: TaskCreate, background: BackgroundTasks, state: Annotated[AppState, Depends(get_state)]
):
    """Create a task and start the agent loop in the background; poll GET /api/tasks/{id}."""
    limit = state.settings.max_task_chars
    if len(body.task) > limit:
        raise ApiError(422, "task_too_long", f"Task is too long (max {limit} characters)")
    if not state.llm.configured:
        raise ApiError(
            503, "llm_not_configured",
            "No LLM API key is configured. Set GROQ_API_KEY in backend/.env and restart the server.",
        )
    try:
        with state.db.connect() as conn:
            task_id, _ = create_task_for_goal(conn, body.task, body.conversation_id)
            detail = build_task_detail(conn, task_id)
    except ConversationNotFound as exc:
        raise ApiError(404, "conversation_not_found", str(exc)) from None
    background.add_task(state.runner.run_task, task_id)
    return detail


@router.get("", response_model=list[TaskSummary])
def list_tasks(
    state: Annotated[AppState, Depends(get_state)],
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: Literal["pending", "running", "completed", "failed"] | None = None,
):
    with state.db.connect() as conn:
        return tasks.list_tasks(conn, limit, offset, status)


@router.get("/{task_id}", response_model=TaskDetail)
def get_task(task_id: int, state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        detail = build_task_detail(conn, task_id)
    if detail is None:
        raise ApiError(404, "task_not_found", f"Task {task_id} not found")
    return detail


@router.post("/{task_id}/feedback", response_model=FeedbackOut)
def submit_feedback(task_id: int, body: FeedbackIn, state: Annotated[AppState, Depends(get_state)]):
    """Rate a finished task (1-5) with an optional comment. Re-submitting updates the rating."""
    try:
        with state.db.connect() as conn:
            return feedback_repo.record_feedback(
                conn, task_id, body.rating, body.comment, body.learn_from_comment
            )
    except feedback_repo.TaskNotFound:
        raise ApiError(404, "task_not_found", f"Task {task_id} not found") from None
    except feedback_repo.TaskNotFinished as exc:
        raise ApiError(409, "task_not_finished", str(exc)) from None
