"""Task and note management. Deliberately has no delete action: only the user can delete via the UI/API."""

from typing import Literal

from pydantic import Field, model_validator

from app.repos import notes
from app.security import find_sensitive
from app.tools.base import StrictArgs, Tool, ToolContext, ToolError, ToolResult, ToolValidationError


class NotesArgs(StrictArgs):
    action: Literal["add_note", "list_notes", "add_todo", "list_todos", "complete_todo"] = Field(
        description="add_note/add_todo need `title`; complete_todo needs `item_id`; list_* take no other fields"
    )
    title: str | None = Field(default=None, min_length=1, max_length=120)
    content: str | None = Field(default=None, max_length=2000)
    item_id: int | None = Field(default=None, ge=1)
    include_done: bool = Field(default=False, description="list_todos only: include completed items")

    @model_validator(mode="after")
    def _check_required(self) -> "NotesArgs":
        if self.action in ("add_note", "add_todo") and not self.title:
            raise ValueError(f"action '{self.action}' requires: title")
        if self.action == "complete_todo" and self.item_id is None:
            raise ValueError("action 'complete_todo' requires: item_id")
        return self


def _run(args: NotesArgs, ctx: ToolContext) -> ToolResult:
    with ctx.db.connect() as conn:
        if args.action in ("add_note", "add_todo"):
            kinds = find_sensitive(f"{args.title} {args.content or ''}")
            if kinds:
                raise ToolValidationError(
                    "Refusing to store sensitive information (" + ", ".join(kinds) + ") in notes"
                )
            kind = "note" if args.action == "add_note" else "todo"
            item = notes.add_item(conn, kind, args.title or "", args.content or "")
            return ToolResult({"item": item}, f"Added {kind} #{item['id']}: {item['title']}")
        if args.action in ("list_notes", "list_todos"):
            kind = "note" if args.action == "list_notes" else "todo"
            items = notes.list_items(conn, kind, include_done=args.include_done or kind == "note")
            titles = "; ".join(f"#{i['id']} {i['title']}" for i in items) or "none"
            return ToolResult({"items": items}, f"{len(items)} {kind}(s): {titles}")
        item = notes.complete_todo(conn, args.item_id or 0)
        if item is None:
            raise ToolError(f"No to-do item with id {args.item_id}")
        return ToolResult({"item": item}, f"Completed to-do #{item['id']}: {item['title']}")


notes_tool = Tool(
    name="notes",
    description="Manage the user's notes and to-do list: add notes, add to-dos, list them, or mark a to-do complete.",
    args_model=NotesArgs,
    handler=_run,
)
