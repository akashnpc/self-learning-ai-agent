"""Tool abstractions and the validating registry.

The LLM never executes anything directly: it names a tool and proposes JSON
arguments. The registry looks the tool up in a fixed allow-list, validates the
arguments against a strict Pydantic model (unknown fields are rejected) and
only then calls the handler. There is no shell, eval or file-system access.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, ValidationError

from app.config import Settings
from app.db import Database


class ToolValidationError(Exception):
    """The tool request itself is wrong (bad/missing arguments). The LLM may repair it."""


class UnknownToolError(ToolValidationError):
    """The requested tool is not in the registry. Not repairable by editing arguments."""


class ToolError(Exception):
    """The tool ran but failed. `retryable` marks transient failures worth retrying as-is."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class StrictArgs(BaseModel):
    """Base class for tool arguments: unknown fields are errors, whitespace is trimmed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@dataclass
class ToolContext:
    db: Database
    settings: Settings
    task_id: int | None = None
    goal: str = ""
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    extras: dict[str, Any] = field(default_factory=dict)  # e.g. the knowledge base


@dataclass
class ToolResult:
    data: dict[str, Any]
    summary: str


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[StrictArgs]
    handler: Callable[[Any, ToolContext], ToolResult]
    guard: Callable[[ToolContext], str | None] | None = None  # returns a refusal reason or None

    def parameters_schema(self) -> dict[str, Any]:
        return _strip_titles(self.args_model.model_json_schema())


def _strip_titles(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip_titles(v) for k, v in node.items() if k != "title"}
    if isinstance(node, list):
        return [_strip_titles(v) for v in node]
    return node


def format_validation_error(err: ValidationError) -> str:
    parts = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "arguments"
        parts.append(f"{loc}: {e['msg']}")  # never echo the offending value back
    return "; ".join(parts)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools)

    def catalog(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "parameters": t.parameters_schema()}
            for t in self._tools.values()
        ]

    def execute(self, name: Any, raw_args: Any, ctx: ToolContext) -> ToolResult:
        tool = self._tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise UnknownToolError(
                f"Unknown tool {str(name)[:40]!r}. Available tools: {', '.join(self._tools)}"
            )
        if not isinstance(raw_args, dict):
            raise ToolValidationError("Tool arguments must be a JSON object")
        try:
            args = tool.args_model.model_validate(raw_args)
        except ValidationError as err:
            raise ToolValidationError(format_validation_error(err)) from None
        if tool.guard is not None:
            refusal = tool.guard(ctx)
            if refusal:
                raise ToolError(refusal, retryable=False)
        return tool.handler(args, ctx)
