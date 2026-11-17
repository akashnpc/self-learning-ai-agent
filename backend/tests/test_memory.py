"""Memory persistence, retrieval, separation from conversation history, and sensitive-data handling."""

import logging

import pytest

from app.db import Database
from app.repos import conversations, memories
from app.security import RedactingFilter, find_sensitive, redact


def test_memories_persist_across_database_instances(settings):
    first = Database(settings.database_path)
    first.migrate()
    with first.connect() as conn:
        memories.create_memory(conn, "I prefer metric units", "preference")
    second = Database(settings.database_path)  # new object, same file == app restart
    second.migrate()  # migrations are idempotent
    with second.connect() as conn:
        assert [m["content"] for m in memories.list_memories(conn)] == ["I prefer metric units"]


def test_retrieval_ranks_by_relevance(db):
    with db.connect() as conn:
        memories.create_memory(conn, "My dog is called Biscuit", "fact")
        memories.create_memory(conn, "I work as a data engineer at Acme", "fact")
        memories.create_memory(conn, "I am allergic to peanuts", "fact")
        found = memories.retrieve(conn, "What is the name of my dog?")
    assert found[0]["content"] == "My dog is called Biscuit"
    assert all("peanuts" not in m["content"] for m in found)  # irrelevant facts are not retrieved


def test_preferences_are_retrievable_without_keyword_overlap(db):
    with db.connect() as conn:
        memories.create_memory(conn, "Always answer concisely", "preference")
        memories.create_memory(conn, "My dog is called Biscuit", "fact")
        found = memories.retrieve(conn, "Convert 5 miles to kilometres")
    assert [m["content"] for m in found] == ["Always answer concisely"]


def test_edit_and_delete(db):
    with db.connect() as conn:
        mem = memories.create_memory(conn, "I live in Paris", "fact")
        updated = memories.update_memory(conn, mem["id"], content="I live in Lyon", category="preference")
        assert updated["content"] == "I live in Lyon" and updated["category"] == "preference"
        assert memories.update_memory(conn, 999, content="x") is None
        assert memories.delete_memory(conn, mem["id"]) is True
        assert memories.delete_memory(conn, mem["id"]) is False
        assert memories.list_memories(conn) == []


def test_duplicate_memory_is_stored_once(db):
    with db.connect() as conn:
        a = memories.create_memory(conn, "I like tea")
        b = memories.create_memory(conn, "  i LIKE tea ")
        assert a["id"] == b["id"] and len(memories.list_memories(conn)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "My password is hunter2",
        "api key gsk_abcdefghijklmnopqrstuvwxyz123456",
        "OpenAI key sk-abcdefghijklmnopqrstu",
        "card 4111 1111 1111 1111",
        "ssn 123-45-6789",
        "-----BEGIN RSA PRIVATE KEY-----",
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123",
    ],
)
def test_sensitive_memories_are_rejected(db, text):
    with db.connect() as conn:
        with pytest.raises(memories.SensitiveContentError):
            memories.create_memory(conn, text)
        assert memories.list_memories(conn) == []


def test_non_sensitive_numbers_are_not_flagged():
    assert find_sensitive("My phone ends in 4242 and I was born in 1990") == []
    assert find_sensitive("order 1234 5678 9012 3456") == []  # fails the Luhn check


def test_memory_validation(db):
    with db.connect() as conn:
        with pytest.raises(ValueError):
            memories.create_memory(conn, "   ")
        with pytest.raises(ValueError):
            memories.create_memory(conn, "x" * 501)
        with pytest.raises(ValueError):
            memories.create_memory(conn, "ok", category="secret")


def test_conversation_history_is_separate_from_memory(db):
    with db.connect() as conn:
        cid = conversations.create_conversation(conn, "chat")
        conversations.add_message(conn, cid, "user", "I like tea and my name is Sam")
        assert memories.list_memories(conn) == []  # talking does not write long-term memory
        memories.create_memory(conn, "I like tea")
        assert len(conversations.list_messages(conn, cid)) == 1  # saving memory does not add messages


def test_redaction_and_log_filter(caplog):
    assert "gsk_" not in redact("my key gsk_abcdefghijklmnopqrstuvwxyz123456 ok")
    assert redact("password: hunter2 and more") == "[REDACTED] and more"
    logger = logging.getLogger("test.redact")
    handler = logging.StreamHandler()
    handler.addFilter(RedactingFilter())
    record = logger.makeRecord("t", logging.INFO, __file__, 1, "key=%s", ("gsk_abcdefghijklmnopqrstuvwxyz123456",), None)
    assert handler.filter(record) and "gsk_" not in record.getMessage()
