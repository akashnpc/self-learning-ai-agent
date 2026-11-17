"""save_memory: lets the agent store a long-term memory, but only when the user asked for it."""

import re
from typing import Literal

from pydantic import Field

from app.repos import memories
from app.tools.base import StrictArgs, Tool, ToolContext, ToolResult, ToolValidationError

# The user's own request must contain an explicit save/remember instruction.
_EXPLICIT = re.compile(
    r"\b(remember|memorize|memorise|save (?:this|that|it)|store (?:this|that|it)|keep in mind|"
    r"don'?t forget|note (?:this|that|down)|from now on|always)\b",
    re.IGNORECASE,
)


class SaveMemoryArgs(StrictArgs):
    content: str = Field(min_length=3, max_length=memories.MAX_CONTENT_CHARS,
                         description="The fact or preference, written as a short standalone sentence")
    category: Literal["preference", "fact"] = "fact"


def _guard(ctx: ToolContext) -> str | None:
    if not _EXPLICIT.search(ctx.goal or ""):
        return "save_memory is only allowed when the user explicitly asks to remember something"
    return None


def _run(args: SaveMemoryArgs, ctx: ToolContext) -> ToolResult:
    try:
        with ctx.db.connect() as conn:
            memory = memories.create_memory(conn, args.content, args.category, source="agent")
    except memories.SensitiveContentError as exc:
        raise ToolValidationError(str(exc)) from None
    return ToolResult({"memory": memory}, f"Saved memory #{memory['id']}: {memory['content']}")


save_memory_tool = Tool(
    name="save_memory",
    description=(
        "Save a long-term memory (a preference or fact about the user). ONLY use when the user explicitly "
        "asks you to remember/save something. Never store passwords, keys, or financial/ID numbers."
    ),
    args_model=SaveMemoryArgs,
    handler=_run,
    guard=_guard,
)
