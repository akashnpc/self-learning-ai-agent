"""Long-term memory management: list, search, create, edit, delete."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.deps import AppState, get_state
from app.errors import ApiError
from app.repos import memories
from app.schemas import MemoryCategory, MemoryCreate, MemoryOut, MemoryUpdate, ScoredMemory

router = APIRouter(prefix="/api/memories", tags=["memory"])


def _value_error(exc: ValueError) -> ApiError:
    code = "sensitive_content" if isinstance(exc, memories.SensitiveContentError) else "invalid_memory"
    return ApiError(422, code, str(exc))


@router.get("", response_model=list[MemoryOut])
def list_memories(
    state: Annotated[AppState, Depends(get_state)],
    q: str | None = Query(None, max_length=200),
    category: MemoryCategory | None = None,
):
    with state.db.connect() as conn:
        return memories.list_memories(conn, q, category)


@router.get("/search", response_model=list[ScoredMemory])
def search_memories(
    state: Annotated[AppState, Depends(get_state)],
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(5, ge=1, le=20),
):
    """Preview which memories the agent would retrieve for a task (with ranking scores)."""
    with state.db.connect() as conn:
        return memories.retrieve(conn, q, limit)


@router.post("", response_model=MemoryOut, status_code=201)
def create_memory(body: MemoryCreate, state: Annotated[AppState, Depends(get_state)]):
    try:
        with state.db.connect() as conn:
            return memories.create_memory(conn, body.content, body.category, source="user")
    except ValueError as exc:
        raise _value_error(exc) from None


@router.patch("/{memory_id}", response_model=MemoryOut)
def update_memory(memory_id: int, body: MemoryUpdate, state: Annotated[AppState, Depends(get_state)]):
    try:
        with state.db.connect() as conn:
            updated = memories.update_memory(conn, memory_id, body.content, body.category)
    except ValueError as exc:
        raise _value_error(exc) from None
    if updated is None:
        raise ApiError(404, "memory_not_found", f"Memory {memory_id} not found")
    return updated


@router.delete("/{memory_id}", status_code=204)
def delete_memory(memory_id: int, state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        if not memories.delete_memory(conn, memory_id):
            raise ApiError(404, "memory_not_found", f"Memory {memory_id} not found")
