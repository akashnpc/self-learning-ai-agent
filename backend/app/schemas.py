"""Request / response models for the REST API."""

from typing import Any, Literal

from pydantic import BaseModel, Field

MemoryCategory = Literal["preference", "fact", "guidance"]


class TaskCreate(BaseModel):
    task: str = Field(min_length=3, description="Natural-language goal for the agent")
    conversation_id: int | None = Field(default=None, description="Continue an existing conversation")


class StepOut(BaseModel):
    id: int
    position: int
    title: str
    rationale: str
    tool_name: str | None
    planned_args: dict[str, Any] | None
    depends_on_previous: bool
    status: Literal["pending", "running", "completed", "failed", "skipped"]
    result_summary: str | None
    error: str | None
    attempts: int
    started_at: str | None
    finished_at: str | None


class ToolExecutionOut(BaseModel):
    id: int
    step_id: int | None
    tool_name: str
    arguments: Any
    status: Literal["success", "error", "invalid"]
    output: Any
    error: str | None
    attempt: int
    duration_ms: int
    created_at: str


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)
    learn_from_comment: bool = Field(
        default=True, description="Save the comment as visible guidance memory for similar future tasks"
    )


class FeedbackOut(BaseModel):
    id: int
    task_id: int
    rating: int
    comment: str | None
    memory_effect: int
    created_at: str
    updated_at: str


class MemoryOut(BaseModel):
    id: int
    content: str
    category: MemoryCategory
    source: Literal["user", "agent", "feedback"]
    usefulness: int
    use_count: int
    created_at: str
    updated_at: str


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    category: Literal["preference", "fact"] = "fact"


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=500)
    category: MemoryCategory | None = None


class ScoredMemory(MemoryOut):
    score: float


class SelfAssessmentOut(BaseModel):
    goal_met: bool | None
    score: float | None
    rationale: str | None = None


class TaskSummary(BaseModel):
    id: int
    conversation_id: int
    goal: str
    status: Literal["pending", "running", "completed", "failed"]
    goal_met: bool | None
    rating: int | None
    step_count: int
    failed_steps: int
    created_at: str
    finished_at: str | None


class TaskDetail(BaseModel):
    id: int
    conversation_id: int
    goal: str
    status: Literal["pending", "running", "completed", "failed"]
    answer: str | None
    error: str | None
    goal_met: bool | None
    llm_calls: int
    created_at: str
    started_at: str | None
    finished_at: str | None
    steps: list[StepOut]
    tool_executions: list[ToolExecutionOut]
    memories_used: list[MemoryOut]
    feedback: FeedbackOut | None
    self_assessment: SelfAssessmentOut | None


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=100_000)


class DocumentOut(BaseModel):
    id: int
    title: str
    created_at: str
    char_count: int
    chunk_count: int


class ConversationOut(BaseModel):
    id: int
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class MessageOut(BaseModel):
    id: int
    conversation_id: int
    task_id: int | None
    role: Literal["user", "assistant"]
    content: str
    created_at: str


class NoteOut(BaseModel):
    id: int
    kind: Literal["note", "todo"]
    title: str
    content: str
    done: bool
    created_at: str
    updated_at: str


class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]
