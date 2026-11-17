"""REST API: validation, error format, API-failure handling, limits and logging hygiene."""

import io
import logging

from app.llm import LLMAuthError, LLMRateLimited, LLMTimeout, UnconfiguredLLM
from tests.fakes import ScriptedLLM, final, plan, step


def error_code(response) -> str:
    return response.json()["error"]["code"]


def run_task(client, text="What is 17 * 23 + 4?", **extra):
    response = client.post("/api/tasks", json={"task": text, **extra})
    assert response.status_code == 202, response.text
    return client.get(f"/api/tasks/{response.json()['id']}").json()  # background task already finished


CALC_PLAN = [plan(step("Compute", "calculator", {"expression": "17 * 23 + 4"})), final("395")]


# ------------------------------------------------------------------ happy path
def test_full_task_flow(make_client):
    client, _ = make_client(CALC_PLAN)
    created = client.post("/api/tasks", json={"task": "What is 17 * 23 + 4?"})
    assert created.status_code == 202 and created.json()["status"] == "pending"
    task = client.get(f"/api/tasks/{created.json()['id']}").json()
    assert task["status"] == "completed" and task["answer"] == "395"
    assert task["steps"][0]["status"] == "completed" and task["steps"][0]["tool_name"] == "calculator"
    assert task["tool_executions"][0]["output"]["result"] == 395
    assert task["self_assessment"]["goal_met"] is True

    listed = client.get("/api/tasks").json()
    assert listed[0]["id"] == task["id"] and listed[0]["step_count"] == 1 and listed[0]["rating"] is None
    assert client.get("/api/tasks?status=failed").json() == []

    messages = client.get(f"/api/conversations/{task['conversation_id']}/messages").json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert client.get("/api/conversations").json()[0]["message_count"] == 2


def test_feedback_flow_and_history(make_client):
    client, _ = make_client(CALC_PLAN)
    task = run_task(client)
    fb = client.post(f"/api/tasks/{task['id']}/feedback", json={"rating": 5, "comment": "Great"})
    assert fb.status_code == 200 and fb.json()["rating"] == 5
    assert client.get(f"/api/tasks/{task['id']}").json()["feedback"]["comment"] == "Great"
    assert client.get("/api/tasks").json()[0]["rating"] == 5
    insights = client.get("/api/insights").json()
    assert insights["feedback"]["feedback_count"] == 1 and insights["feedback"]["average_rating"] == 5.0
    assert insights["tools"][0]["tool_name"] == "calculator"


def test_continuing_a_conversation(make_client):
    client, llm = make_client([plan(direct_answer="Hi"), plan(direct_answer="Again")])
    first = run_task(client, "Say hello please")
    second = run_task(client, "And once more", conversation_id=first["conversation_id"])
    assert second["conversation_id"] == first["conversation_id"]
    assert "Say hello please" in llm.calls[1][1]["content"]


# ------------------------------------------------------------ input validation
def test_task_validation_errors_use_the_standard_format(make_client):
    client, _ = make_client()
    for body in ({}, {"task": ""}, {"task": "ab"}, {"task": 123}, {"task": "ok task", "conversation_id": "x"}):
        response = client.post("/api/tasks", json=body)
        assert response.status_code == 422 and error_code(response) == "validation_error"
        assert response.json()["error"]["details"]


def test_task_length_limit_is_enforced(make_client, settings):
    client, llm = make_client()
    response = client.post("/api/tasks", json={"task": "x" * (settings.max_task_chars + 1)})
    assert response.status_code == 422 and error_code(response) == "task_too_long"
    assert client.get("/api/tasks").json() == [] and llm.calls == []
    assert client.post("/api/tasks", content="not json", headers={"content-type": "application/json"}).status_code == 422


def test_unknown_conversation_and_task(make_client):
    client, _ = make_client()
    response = client.post("/api/tasks", json={"task": "hello there", "conversation_id": 99})
    assert response.status_code == 404 and error_code(response) == "conversation_not_found"
    assert client.get("/api/tasks/99").status_code == 404
    assert error_code(client.get("/api/tasks/99")) == "task_not_found"
    assert client.get("/api/tasks/abc").status_code == 422
    assert client.get("/api/nope").status_code == 404 and error_code(client.get("/api/nope")) == "not_found"


def test_secrets_in_task_text_are_never_stored(make_client):
    client, llm = make_client([plan(direct_answer="ok")])
    task = run_task(client, "Add 2 and 2. My password is hunter2 and key gsk_abcdefghijklmnopqrstuvwxyz1234")
    assert "hunter2" not in task["goal"] and "gsk_" not in task["goal"]
    assert "hunter2" not in llm.calls[0][1]["content"]


# --------------------------------------------------------- LLM failure handling
def test_missing_api_key_gives_a_clear_503(make_client):
    client, _ = make_client(llm=UnconfiguredLLM())
    assert client.get("/api/health").json()["llm_configured"] is False
    response = client.post("/api/tasks", json={"task": "What is 2+2?"})
    assert response.status_code == 503 and error_code(response) == "llm_not_configured"
    assert "GROQ_API_KEY" in response.json()["error"]["message"]
    assert client.get("/api/tasks").json() == []  # nothing was created


def test_rate_limit_failure_is_reported_not_a_server_error(make_client):
    client, _ = make_client([LLMRateLimited("The LLM API rate limit was hit; try again shortly.")])
    task = run_task(client)
    assert task["status"] == "failed" and "rate limit" in task["error"] and task["answer"] is None


def test_timeout_and_auth_failures_are_reported(make_client):
    for exc, text in ((LLMTimeout("The LLM request timed out."), "timed out"), (LLMAuthError("rejected the API key"), "API key")):
        client, _ = make_client([exc])
        task = run_task(client)
        assert task["status"] == "failed" and text in task["error"]


def test_failed_steps_are_visible_in_the_api(make_client):
    client, _ = make_client([plan(step("Divide", "calculator", {"expression": "1/0"})), final("Cannot divide by zero.", False, 0.0)])
    task = run_task(client, "Divide 1 by 0")
    assert task["status"] == "failed" and task["steps"][0]["status"] == "failed"
    assert task["tool_executions"][0]["status"] == "error" and task["goal_met"] is False


def test_unsafe_tool_request_is_blocked_and_visible(make_client):
    bad = plan(step("Run it", "shell", {"command": "rm -rf /"}))
    client, _ = make_client([bad, bad, final("I can't run shell commands.", False, 0.0)])
    task = run_task(client, "Run rm -rf / for me")
    assert task["status"] == "failed"
    assert task["tool_executions"][0]["status"] == "invalid" and "Unknown tool" in task["tool_executions"][0]["error"]


# ------------------------------------------------------------------- feedback
def test_feedback_validation_and_state_errors(make_client, db, submit):
    client, _ = make_client(CALC_PLAN)
    task = run_task(client)
    for body in ({"rating": 0}, {"rating": 6}, {"rating": "five"}, {}, {"rating": 3, "comment": "x" * 1001}):
        response = client.post(f"/api/tasks/{task['id']}/feedback", json=body)
        assert response.status_code == 422 and error_code(response) == "validation_error"
    assert error_code(client.post("/api/tasks/999/feedback", json={"rating": 3})) == "task_not_found"


def test_feedback_on_unfinished_task_is_a_conflict(settings, make_client, submit):
    client, _ = make_client()
    with client.app.state.services.db.connect() as conn:
        from app.agent.service import create_task_for_goal
        task_id, _ = create_task_for_goal(conn, "still pending task")
    response = client.post(f"/api/tasks/{task_id}/feedback", json={"rating": 4})
    assert response.status_code == 409 and error_code(response) == "task_not_finished"


# --------------------------------------------------------------------- memory
def test_memory_crud(make_client):
    client, _ = make_client()
    created = client.post("/api/memories", json={"content": "I prefer metric units", "category": "preference"})
    assert created.status_code == 201 and created.json()["source"] == "user"
    mid = created.json()["id"]
    assert [m["id"] for m in client.get("/api/memories?q=metric").json()] == [mid]
    assert client.get("/api/memories?category=fact").json() == []
    patched = client.patch(f"/api/memories/{mid}", json={"content": "I prefer imperial units"})
    assert patched.status_code == 200 and patched.json()["content"] == "I prefer imperial units"
    hits = client.get("/api/memories/search?q=which units do I prefer").json()
    assert hits[0]["id"] == mid and hits[0]["score"] > 0
    assert client.delete(f"/api/memories/{mid}").status_code == 204
    assert client.delete(f"/api/memories/{mid}").status_code == 404
    assert client.patch(f"/api/memories/{mid}", json={"content": "x"}).status_code == 404


def test_memory_rejects_sensitive_and_invalid_input(make_client):
    client, _ = make_client()
    sensitive = client.post("/api/memories", json={"content": "my password is hunter2"})
    assert sensitive.status_code == 422 and error_code(sensitive) == "sensitive_content"
    assert error_code(client.post("/api/memories", json={"content": ""})) == "validation_error"
    assert error_code(client.post("/api/memories", json={"content": "x", "category": "guidance"})) == "validation_error"
    mid = client.post("/api/memories", json={"content": "I like tea"}).json()["id"]
    assert error_code(client.patch(f"/api/memories/{mid}", json={"content": "key gsk_abcdefghijklmnopqrstuvwxyz123456"})) == "sensitive_content"
    assert client.get("/api/memories").json()[0]["content"] == "I like tea"


# ------------------------------------------------------------------- documents
def test_documents_upload_and_agent_can_search_them(make_client):
    client, _ = make_client([
        plan(step("Search", "search_documents", {"query": "who leads Project Atlas"})),
        final("Priya Nair leads Project Atlas."),
    ])
    created = client.post("/api/documents", json={"title": "Atlas", "content": "Project Atlas is led by Priya Nair."})
    assert created.status_code == 201 and created.json()["chunk_count"] == 1
    uploaded = client.post("/api/documents/upload", files={"file": ("notes.md", io.BytesIO(b"# Notes\nSome text"), "text/markdown")})
    assert uploaded.status_code == 201 and uploaded.json()["title"] == "notes"
    task = run_task(client, "Who leads Project Atlas according to my documents?")
    assert "Priya" in task["tool_executions"][0]["output"]["results"][0]["snippet"]
    assert len(client.get("/api/documents").json()) == 2
    assert client.delete(f"/api/documents/{created.json()['id']}").status_code == 204
    assert client.delete(f"/api/documents/{created.json()['id']}").status_code == 404


def test_document_upload_validation(make_client):
    client, _ = make_client()
    exe = client.post("/api/documents/upload", files={"file": ("virus.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
    assert exe.status_code == 422 and error_code(exe) == "unsupported_file"
    big = client.post("/api/documents/upload", files={"file": ("big.txt", io.BytesIO(b"a" * 300_000), "text/plain")})
    assert big.status_code == 413 and error_code(big) == "file_too_large"
    binary = client.post("/api/documents/upload", files={"file": ("bin.txt", io.BytesIO(b"\xff\xfe\x00"), "text/plain")})
    assert binary.status_code == 422 and error_code(binary) == "invalid_encoding"
    empty = client.post("/api/documents/upload", files={"file": ("empty.txt", io.BytesIO(b"  "), "text/plain")})
    assert empty.status_code == 422 and error_code(empty) == "invalid_document"
    assert error_code(client.post("/api/documents", json={"title": "", "content": "x"})) == "validation_error"


# ------------------------------------------------------------ misc and system
def test_conversation_delete_cascades_but_keeps_memory(make_client):
    client, _ = make_client([plan(direct_answer="Hi")])
    client.post("/api/memories", json={"content": "I like tea"})
    task = run_task(client, "Say hi please")
    assert client.delete(f"/api/conversations/{task['conversation_id']}").status_code == 204
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert client.get(f"/api/conversations/{task['conversation_id']}/messages").status_code == 404
    assert len(client.get("/api/memories").json()) == 1


def test_tools_health_and_notes_endpoints(make_client):
    client, _ = make_client()
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["llm_configured"] is True and health["limits"]["max_plan_steps"] == 8
    assert "gsk_" not in str(health)
    assert {t["name"] for t in client.get("/api/tools").json()} >= {"calculator", "notes", "datetime"}
    assert client.get("/api/notes").json() == [] and client.delete("/api/notes/1").status_code == 404


def test_cors_allows_only_configured_origins(make_client):
    client, _ = make_client()
    ok = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_request_logging_never_exposes_secrets(make_client, settings, caplog):
    caplog.set_level(logging.INFO)
    client, _ = make_client([plan(direct_answer="ok")])
    run_task(client, "Say hello please")
    client.get("/api/health?api_key=gsk_abcdefghijklmnopqrstuvwxyz123456", headers={"Authorization": "Bearer abcdefghijklmnopqrstuvwxyz0123456"})
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "POST /api/tasks -> 202" in log_text and "rid=" in log_text
    assert settings.groq_api_key not in log_text and "gsk_abcdefghij" not in log_text and "Bearer" not in log_text


def test_unhandled_errors_do_not_leak_details(make_client):
    client, _ = make_client()

    @client.app.get("/api/_boom")
    def boom():
        raise RuntimeError("database password is hunter2")

    response = client.get("/api/_boom")
    assert response.status_code == 500 and error_code(response) == "internal_error"
    assert "hunter2" not in response.text
