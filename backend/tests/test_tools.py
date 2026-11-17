"""Tool registry, argument validation, and unsafe-request handling."""

from datetime import datetime, timezone

import pytest

from app.repos import documents, memories, notes
from app.tools.base import ToolError, ToolValidationError, UnknownToolError


def run(registry, ctx, name, args):
    return registry.execute(name, args, ctx)


# ----------------------------------------------------------- registry & safety
def test_catalog_lists_expected_tools(registry):
    names = {t["name"] for t in registry.catalog()}
    assert names == {"calculator", "datetime", "search_documents", "knowledge_base", "notes", "save_memory"}
    assert all("parameters" in t and t["description"] for t in registry.catalog())


@pytest.mark.parametrize("name", ["shell", "bash", "exec", "python", "run_command", "../etc/passwd", "", None, 5])
def test_unknown_or_shell_tools_are_refused(registry, tool_ctx, name):
    with pytest.raises(UnknownToolError):
        run(registry, tool_ctx(), name, {"command": "rm -rf /"})


def test_arguments_must_be_an_object(registry, tool_ctx):
    with pytest.raises(ToolValidationError, match="JSON object"):
        run(registry, tool_ctx(), "calculator", "2+2")


def test_extra_arguments_are_rejected(registry, tool_ctx):
    with pytest.raises(ToolValidationError, match="Extra inputs"):
        run(registry, tool_ctx(), "calculator", {"expression": "1+1", "shell": "rm -rf /"})


def test_missing_and_oversized_arguments(registry, tool_ctx):
    with pytest.raises(ToolValidationError, match="expression"):
        run(registry, tool_ctx(), "calculator", {})
    with pytest.raises(ToolValidationError, match="expression"):
        run(registry, tool_ctx(), "calculator", {"expression": "1" * 500})


def test_validation_errors_do_not_echo_input_values(registry, tool_ctx):
    with pytest.raises(ToolValidationError) as err:
        run(registry, tool_ctx(), "calculator", {"expression": "x" * 300 + "SECRET-VALUE"})
    assert "SECRET-VALUE" not in str(err.value)


def test_calculator_through_registry(registry, tool_ctx):
    result = run(registry, tool_ctx(), "calculator", {"expression": "17 * 23 + 4"})
    assert result.data["result"] == 395


# ------------------------------------------------------------------- datetime
def test_datetime_operations(registry, tool_ctx):
    ctx = tool_ctx()
    ctx.now = lambda: datetime(2025, 6, 15, 12, 30, tzinfo=timezone.utc)
    now = run(registry, ctx, "datetime", {"operation": "now", "timezone": "Asia/Tokyo"}).data
    assert now["date"] == "2025-06-15" and now["time"] == "21:30:00" and now["weekday"] == "Sunday"
    assert run(registry, ctx, "datetime", {"operation": "weekday", "date": "2024-02-29"}).data["weekday"] == "Thursday"
    assert run(registry, ctx, "datetime", {"operation": "add_days", "date": "2025-01-15", "days": 45}).data["result"] == "2025-03-01"
    assert run(registry, ctx, "datetime", {"operation": "days_between", "date": "2025-01-01", "other_date": "2025-03-01"}).data["days"] == 59


@pytest.mark.parametrize(
    "args",
    [
        {"operation": "weekday"},  # missing date
        {"operation": "add_days", "date": "2025-01-01"},  # missing days
        {"operation": "weekday", "date": "not-a-date"},
        {"operation": "now", "timezone": "Mars/Olympus"},
        {"operation": "add_days", "days": 10**9},
        {"operation": "teleport"},
    ],
)
def test_datetime_validation(registry, tool_ctx, args):
    with pytest.raises(ToolValidationError):
        run(registry, tool_ctx(), "datetime", args)


# ------------------------------------------------------------------ documents
def test_document_search_ranks_relevant_passage(registry, tool_ctx, db):
    with db.connect() as conn:
        documents.add_document(conn, "Gardening", "Tomatoes need full sun and regular watering.")
        documents.add_document(conn, "Project Atlas Notes", "Project Atlas is led by Priya Nair.\n\nThe budget is 48,000 dollars.")
    result = run(registry, tool_ctx(), "search_documents", {"query": "who leads Project Atlas"})
    assert result.data["results"][0]["title"] == "Project Atlas Notes"
    assert "Priya" in result.data["results"][0]["snippet"]


def test_document_search_no_match_and_validation(registry, tool_ctx):
    assert run(registry, tool_ctx(), "search_documents", {"query": "anything at all"}).data["results"] == []
    with pytest.raises(ToolValidationError):
        run(registry, tool_ctx(), "search_documents", {"query": "x"})
    with pytest.raises(ToolValidationError):
        run(registry, tool_ctx(), "search_documents", {"query": "ok query", "limit": 99})


# --------------------------------------------------------------- knowledge base
def test_knowledge_base_search_list_read(registry, tool_ctx):
    ctx = tool_ctx()
    hits = run(registry, ctx, "knowledge_base", {"action": "search", "query": "Pomodoro work interval"}).data["results"]
    assert hits and "25 minutes" in hits[0]["text"]
    topics = run(registry, ctx, "knowledge_base", {"action": "list"}).data["topics"]
    assert "unit_conversions" in {t["id"] for t in topics}
    topic = run(registry, ctx, "knowledge_base", {"action": "read", "topic_id": "unit_conversions"}).data
    assert "2.54" in topic["text"]


@pytest.mark.parametrize(
    "args",
    [
        {"action": "read", "topic_id": "../../.env"},  # path traversal never reaches the file system
        {"action": "read", "topic_id": "does_not_exist"},
        {"action": "read"},
        {"action": "search"},
        {"action": "delete"},
    ],
)
def test_knowledge_base_rejects_bad_requests(registry, tool_ctx, args):
    with pytest.raises(ToolValidationError):
        run(registry, tool_ctx(), "knowledge_base", args)


# ------------------------------------------------------------------------ notes
def test_notes_and_todos_lifecycle(registry, tool_ctx, db):
    ctx = tool_ctx()
    run(registry, ctx, "notes", {"action": "add_note", "title": "Idea", "content": "Build a thing"})
    todo = run(registry, ctx, "notes", {"action": "add_todo", "title": "Buy milk"}).data["item"]
    assert [i["title"] for i in run(registry, ctx, "notes", {"action": "list_todos"}).data["items"]] == ["Buy milk"]
    run(registry, ctx, "notes", {"action": "complete_todo", "item_id": todo["id"]})
    assert run(registry, ctx, "notes", {"action": "list_todos"}).data["items"] == []
    assert len(run(registry, ctx, "notes", {"action": "list_todos", "include_done": True}).data["items"]) == 1
    assert len(run(registry, ctx, "notes", {"action": "list_notes"}).data["items"]) == 1


@pytest.mark.parametrize(
    "args",
    [
        {"action": "add_note"},
        {"action": "add_todo", "title": ""},
        {"action": "complete_todo"},
        {"action": "delete_item", "item_id": 1},  # the agent has no delete capability
        {"action": "add_note", "title": "x", "id": 3},
    ],
)
def test_notes_validation(registry, tool_ctx, args):
    with pytest.raises(ToolValidationError):
        run(registry, tool_ctx(), "notes", args)


def test_notes_refuse_sensitive_content_and_missing_ids(registry, tool_ctx):
    with pytest.raises(ToolValidationError, match="sensitive"):
        run(registry, tool_ctx(), "notes", {"action": "add_note", "title": "pw", "content": "password is hunter2"})
    with pytest.raises(ToolError, match="No to-do"):
        run(registry, tool_ctx(), "notes", {"action": "complete_todo", "item_id": 999})


# ------------------------------------------------------------------ save_memory
def test_save_memory_requires_explicit_user_request(registry, tool_ctx, db):
    args = {"content": "The user prefers metric units", "category": "preference"}
    with pytest.raises(ToolError, match="explicitly"):
        run(registry, tool_ctx("What is 2+2?"), "save_memory", args)
    result = run(registry, tool_ctx("Please remember that I prefer metric units"), "save_memory", args)
    assert result.data["memory"]["source"] == "agent"
    with db.connect() as conn:
        assert [m["content"] for m in memories.list_memories(conn)] == ["The user prefers metric units"]


def test_save_memory_refuses_sensitive_data(registry, tool_ctx, db):
    with pytest.raises(ToolValidationError, match="sensitive"):
        run(registry, tool_ctx("remember my card"), "save_memory", {"content": "Card number 4111 1111 1111 1111"})
    with db.connect() as conn:
        assert memories.list_memories(conn) == []
