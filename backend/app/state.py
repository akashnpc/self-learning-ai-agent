"""Allowed status transitions for tasks and execution steps.

Terminal states (completed / failed / skipped) can never be left, so a finished
task or step can't silently be resurrected or double-completed.
"""

TASK_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "failed"},
    "running": {"completed", "failed"},
    "completed": set(),
    "failed": set(),
}

STEP_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "skipped", "failed"},
    "running": {"completed", "failed"},
    "completed": set(),
    "failed": set(),
    "skipped": set(),
}


class InvalidTransition(Exception):
    pass


def check_transition(kind: str, current: str, new: str) -> None:
    table = TASK_TRANSITIONS if kind == "task" else STEP_TRANSITIONS
    if new not in table.get(current, set()):
        raise InvalidTransition(f"Invalid {kind} transition: {current} -> {new}")
