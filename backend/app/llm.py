"""LLM client for Groq's OpenAI-compatible chat completions API (JSON mode).

Handles timeouts, 429 rate limits (honouring `retry-after`), 5xx errors and
malformed JSON. The API key is only ever sent in the Authorization header and
never appears in exceptions or logs.
"""

import json
import logging
import re
import time
from typing import Any, Protocol

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 20.0


class LLMError(Exception):
    """Base class for all LLM failures. Messages are safe to show to users."""


class LLMNotConfigured(LLMError):
    pass


class LLMAuthError(LLMError):
    pass


class LLMRateLimited(LLMError):
    pass


class LLMTimeout(LLMError):
    pass


class LLMUnavailable(LLMError):
    pass


class LLMBadResponse(LLMError):
    pass


class LLMClient(Protocol):
    configured: bool

    def chat_json(self, messages: list[dict[str, str]], max_tokens: int = 1500) -> dict[str, Any]:
        """Send chat messages and return the model's reply parsed as a JSON object."""
        ...


class UnconfiguredLLM:
    """Used when no API key is set; every call fails with a helpful message."""

    configured = False

    def chat_json(self, messages: list[dict[str, str]], max_tokens: int = 1500) -> dict[str, Any]:
        raise LLMNotConfigured(
            "No LLM API key configured. Set GROQ_API_KEY in backend/.env (see .env.example)."
        )


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMBadResponse("The model did not return JSON.") from None
        try:
            value = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            raise LLMBadResponse("The model returned malformed JSON.") from None
    if not isinstance(value, dict):
        raise LLMBadResponse("The model returned JSON that is not an object.")
    return value


class GroqClient:
    configured = True

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.groq.com/openai/v1",
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ):
        self.model = model
        self.max_retries = max_retries
        self.backoff = backoff
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}"},
            transport=transport,
        )

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), MAX_BACKOFF_SECONDS)
            except ValueError:
                pass
        return min(self.backoff * (2**attempt), MAX_BACKOFF_SECONDS)

    def chat_json(self, messages: list[dict[str, str]], max_tokens: int = 1500) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        last_error: LLMError = LLMUnavailable("LLM request failed.")
        for attempt in range(self.max_retries + 1):
            retry_after: str | None = None
            try:
                resp = self._client.post("/chat/completions", json=payload)
            except httpx.TimeoutException:
                last_error = LLMTimeout("The LLM request timed out.")
            except httpx.TransportError:
                last_error = LLMUnavailable("Could not reach the LLM service.")
            else:
                status = resp.status_code
                if status == 200:
                    return self._extract(resp)
                if status in (401, 403):
                    raise LLMAuthError("The LLM API rejected the API key (check GROQ_API_KEY).")
                if status == 429:
                    retry_after = resp.headers.get("retry-after")
                    last_error = LLMRateLimited("The LLM API rate limit was hit; try again shortly.")
                elif status >= 500:
                    last_error = LLMUnavailable(f"The LLM service returned HTTP {status}.")
                elif status == 400 and "json_validate_failed" in resp.text:
                    last_error = LLMBadResponse("The model failed to produce valid JSON.")
                else:
                    raise LLMBadResponse(f"The LLM API rejected the request (HTTP {status}).")
            if attempt < self.max_retries:
                delay = self._delay(attempt, retry_after)
                logger.warning("LLM call failed (%s); retrying in %.1fs", last_error, delay)
                self._sleep(delay)
        raise last_error

    @staticmethod
    def _extract(resp: httpx.Response) -> dict[str, Any]:
        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMBadResponse("Unexpected response format from the LLM API.") from None
        if not isinstance(content, str) or not content.strip():
            raise LLMBadResponse("The model returned an empty response.")
        return parse_json_object(content)


def build_llm(settings: Settings) -> LLMClient:
    if not settings.groq_api_key.strip():
        return UnconfiguredLLM()
    return GroqClient(
        api_key=settings.groq_api_key.strip(),
        model=settings.groq_model,
        base_url=settings.groq_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
