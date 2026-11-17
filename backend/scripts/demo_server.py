"""OFFLINE DEMO SERVER: for UI development and screenshots only.

Runs the real application (real tools, database, agent loop, API) but replaces the
LLM with a tiny scripted stand-in that only understands the example prompts shown in
the UI. It is NOT a language model and is never used unless you start this script.
Uses its own database (backend/data/demo.db), so your real data is untouched.

    python scripts/demo_server.py
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from app.config import BACKEND_DIR, Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _step(title, tool, args):
    return {"title": title, "tool": tool, "args": args, "depends_on_previous": False, "rationale": "Scripted demo plan"}


PLANS = [
    ("15% of 240", [
        _step("Compute 15% of 240", "calculator", {"expression": "0.15 * 240"}),
        _step("Add 36 to the result", "calculator", {"expression": "0.15 * 240 + 36"}),
    ]),
    ("2024-02-29", [
        _step("Find the weekday of 2024-02-29", "datetime", {"operation": "weekday", "date": "2024-02-29"}),
        _step("Count days until 2025-01-01", "datetime", {"operation": "days_between", "date": "2024-02-29", "other_date": "2025-01-01"}),
    ]),
    ("pomodoro", [_step("Look up the Pomodoro interval", "knowledge_base", {"action": "search", "query": "Pomodoro work interval"})]),
    ("to-do", [
        _step("Add the to-do", "notes", {"action": "add_todo", "title": "Buy milk"}),
        _step("List the to-dos", "notes", {"action": "list_todos"}),
    ]),
    ("remember that", [_step("Save the preference", "save_memory", {"content": "The user prefers answers in metric units", "category": "preference"})]),
    ("10 / 0", [_step("Divide 10 by 0", "calculator", {"expression": "10 / 0"})]),
]


class DemoLLM:
    configured = True

    def chat_json(self, messages, max_tokens=1500):
        system, user = messages[0]["content"], messages[1]["content"]
        if system.startswith("You are the planning module"):
            goal = user.split("User goal:\n", 1)[1].lower()
            for needle, steps in PLANS:
                if needle in goal:
                    return {"steps": steps, "direct_answer": None}
            return {"steps": [], "direct_answer": "(Scripted demo model) I only understand the example prompts shown above the box."}
        if system.startswith("You write the final answer"):
            lines = user.split("Step results:\n", 1)[1].splitlines()
            failed = any("[failed]" in line for line in lines)
            body = "\n".join(re.sub(r"^Step (\d+) \[(\w+)\] ", r"Step \1 (\2): ", line) for line in lines)
            prefix = "I could not finish everything. " if failed else ""
            return {"answer": f"{prefix}(Scripted demo model) Step results:\n{body}", "goal_met": not failed,
                    "self_score": 0.0 if failed else 0.95, "rationale": "Scripted demo assessment."}
        return {"args": {}, "result": json.dumps({})}


if __name__ == "__main__":
    settings = Settings(
        _env_file=None,
        groq_api_key="offline-demo",
        groq_model="scripted-demo-model",
        database_path=str(BACKEND_DIR / "data" / "demo.db"),
    )
    print("Offline demo server: scripted LLM stand-in, separate database. Not a real model.")
    uvicorn.run(create_app(settings, DemoLLM()), host="127.0.0.1", port=8000, log_level="info")
