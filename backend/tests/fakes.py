"""Test doubles. No test ever calls a real LLM API."""

from typing import Any, Callable


class ScriptedLLM:
    """Returns queued replies in order. A reply may be a dict, an Exception (raised) or a callable."""

    configured = True

    def __init__(self, replies: list[Any] | None = None):
        self.replies = list(replies or [])
        self.calls: list[list[dict[str, str]]] = []

    def chat_json(self, messages: list[dict[str, str]], max_tokens: int = 1500) -> dict[str, Any]:
        self.calls.append(messages)
        if not self.replies:
            raise AssertionError("ScriptedLLM received more calls than scripted replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(messages)
        return reply


class FunctionLLM:
    """Delegates every call to a function(messages) -> dict."""

    configured = True

    def __init__(self, fn: Callable[[list[dict[str, str]]], dict[str, Any]]):
        self.fn = fn
        self.calls: list[list[dict[str, str]]] = []

    def chat_json(self, messages: list[dict[str, str]], max_tokens: int = 1500) -> dict[str, Any]:
        self.calls.append(messages)
        return self.fn(messages)


def plan(*steps: dict[str, Any], direct_answer: str | None = None) -> dict[str, Any]:
    return {"steps": list(steps), "direct_answer": direct_answer}


def step(title: str, tool: str | None, args: dict | None = None, depends: bool = False) -> dict[str, Any]:
    return {"title": title, "tool": tool, "args": args, "depends_on_previous": depends, "rationale": "test"}


def final(answer: str = "Done.", goal_met: bool = True, score: float = 0.9) -> dict[str, Any]:
    return {"answer": answer, "goal_met": goal_met, "self_score": score, "rationale": "test"}
