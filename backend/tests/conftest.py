import pytest
from fastapi.testclient import TestClient

from app.agent.runner import AgentRunner
from app.agent.service import create_task_for_goal
from app.config import BACKEND_DIR, Settings
from app.db import Database
from app.main import create_app
from app.tools import build_registry
from app.tools.base import ToolContext
from app.tools.knowledge_base import KnowledgeBase
from tests.fakes import ScriptedLLM


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        groq_api_key="gsk_test_key_not_real_0123456789",
        database_path=str(tmp_path / "test.db"),
        knowledge_base_dir=str(BACKEND_DIR / "knowledge_base"),
        retry_backoff_seconds=0,
    )


@pytest.fixture
def db(settings) -> Database:
    database = Database(settings.database_path)
    database.migrate()
    return database


@pytest.fixture
def kb(settings) -> KnowledgeBase:
    return KnowledgeBase(settings.knowledge_base_dir)


@pytest.fixture
def tool_ctx(db, settings, kb):
    def _make(goal: str = "") -> ToolContext:
        return ToolContext(db=db, settings=settings, goal=goal, extras={"knowledge_base": kb})

    return _make


@pytest.fixture
def registry():
    return build_registry()


@pytest.fixture
def make_runner(db, settings, kb):
    """make_runner(replies, registry=None, settings=None) -> (runner, llm)."""

    def _make(replies, registry=None, custom_settings=None):
        llm = ScriptedLLM(replies)
        runner = AgentRunner(
            db, llm, registry or build_registry(), custom_settings or settings, kb, sleep=lambda s: None
        )
        return runner, llm

    return _make


@pytest.fixture
def submit(db):
    """submit(goal) -> task_id for a pending task."""

    def _submit(goal: str, conversation_id=None) -> int:
        with db.connect() as conn:
            task_id, _ = create_task_for_goal(conn, goal, conversation_id)
        return task_id

    return _submit


@pytest.fixture
def make_client(settings):
    """make_client(replies, llm=None) -> (TestClient, llm)."""

    def _make(replies=(), llm=None, custom_settings=None):
        llm = llm or ScriptedLLM(list(replies))
        app = create_app(custom_settings or settings, llm)
        return TestClient(app, raise_server_exceptions=False), llm

    return _make
