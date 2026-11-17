"""Task creation shared by the API and the evaluation harness."""

import sqlite3

from app.repos import conversations, tasks
from app.security import redact


class ConversationNotFound(LookupError):
    pass


def create_task_for_goal(
    conn: sqlite3.Connection, goal: str, conversation_id: int | None = None
) -> tuple[int, int]:
    """Create a pending task (and conversation / user message). Returns (task_id, conversation_id).

    Sensitive values (keys, passwords, card numbers) are redacted before anything
    is stored or sent to the LLM.
    """
    goal = redact(" ".join(goal.split()))
    if conversation_id is None:
        conversation_id = conversations.create_conversation(conn, goal)
    elif conversations.get_conversation(conn, conversation_id) is None:
        raise ConversationNotFound(f"Conversation {conversation_id} not found")
    task_id = tasks.create_task(conn, conversation_id, goal)
    conversations.add_message(conn, conversation_id, "user", goal, task_id=task_id)
    return task_id, conversation_id
