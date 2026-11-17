"""GroqClient behaviour against a mocked HTTP transport (no network, no real key)."""

import json

import httpx
import pytest

from app.llm import (
    GroqClient, LLMAuthError, LLMBadResponse, LLMNotConfigured, LLMRateLimited, LLMTimeout,
    LLMUnavailable, UnconfiguredLLM, build_llm, parse_json_object,
)

KEY = "gsk_secret_value_that_must_never_leak_123456"
MESSAGES = [{"role": "user", "content": "hi"}]


def ok(content: str):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def make_client(handler, max_retries=3):
    sleeps: list[float] = []
    client = GroqClient(
        KEY, "test-model", transport=httpx.MockTransport(handler), max_retries=max_retries,
        backoff=1.0, sleep=sleeps.append,
    )
    return client, sleeps


def test_successful_call_uses_json_mode_and_bearer_auth():
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return ok('{"answer": 42}')

    client, _ = make_client(handler)
    assert client.chat_json(MESSAGES) == {"answer": 42}
    assert seen["auth"] == f"Bearer {KEY}" and seen["url"].endswith("/openai/v1/chat/completions")
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["model"] == "test-model" and seen["body"]["messages"] == MESSAGES


def test_rate_limit_is_retried_honouring_retry_after():
    responses = [httpx.Response(429, headers={"retry-after": "3"}), ok('{"ok": true}')]
    client, sleeps = make_client(lambda request: responses.pop(0))
    assert client.chat_json(MESSAGES) == {"ok": True}
    assert sleeps == [3.0]


def test_rate_limit_gives_up_after_max_retries():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429)

    client, sleeps = make_client(handler, max_retries=2)
    with pytest.raises(LLMRateLimited):
        client.chat_json(MESSAGES)
    assert len(calls) == 3 and sleeps == [1.0, 2.0]  # exponential backoff


def test_timeout_is_retried_then_reported():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    client, sleeps = make_client(handler, max_retries=1)
    with pytest.raises(LLMTimeout):
        client.chat_json(MESSAGES)
    assert len(sleeps) == 1


def test_connection_errors_and_server_errors_map_to_unavailable():
    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    client, _ = make_client(refused, max_retries=0)
    with pytest.raises(LLMUnavailable):
        client.chat_json(MESSAGES)
    client, _ = make_client(lambda request: httpx.Response(503), max_retries=0)
    with pytest.raises(LLMUnavailable):
        client.chat_json(MESSAGES)


def test_auth_error_is_not_retried_and_never_leaks_the_key():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401, json={"error": {"message": f"bad key {KEY}"}})

    client, sleeps = make_client(handler)
    with pytest.raises(LLMAuthError) as err:
        client.chat_json(MESSAGES)
    assert len(calls) == 1 and not sleeps and KEY not in str(err.value)


def test_client_error_is_not_retried():
    client, sleeps = make_client(lambda request: httpx.Response(400, text="bad request"))
    with pytest.raises(LLMBadResponse):
        client.chat_json(MESSAGES)
    assert not sleeps


def test_json_validation_failure_from_provider_is_retried():
    responses = [httpx.Response(400, text='{"error":{"code":"json_validate_failed"}}'), ok('{"a": 1}')]
    client, _ = make_client(lambda request: responses.pop(0))
    assert client.chat_json(MESSAGES) == {"a": 1}


@pytest.mark.parametrize("content", ["not json at all", "[1, 2, 3]", "", "{broken"])
def test_bad_model_output_is_reported(content):
    client, _ = make_client(lambda request: ok(content))
    with pytest.raises(LLMBadResponse):
        client.chat_json(MESSAGES)


def test_unexpected_response_shape():
    client, _ = make_client(lambda request: httpx.Response(200, json={"nope": 1}))
    with pytest.raises(LLMBadResponse):
        client.chat_json(MESSAGES)


def test_parse_json_object_tolerates_fences_and_prose():
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_object('Sure! {"a": {"b": 2}} Hope that helps') == {"a": {"b": 2}}


def test_unconfigured_client(settings):
    with pytest.raises(LLMNotConfigured):
        UnconfiguredLLM().chat_json(MESSAGES)
    assert build_llm(settings.model_copy(update={"groq_api_key": "  "})).configured is False
    assert build_llm(settings).configured is True
