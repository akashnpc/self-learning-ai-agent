"""FastAPI application factory."""

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.access import install_access_gate
from app.agent.runner import AgentRunner
from app.api import content, insights, memories, tasks
from app.config import Settings, get_settings
from app.db import Database
from app.deps import AppState
from app.errors import register_error_handlers
from app.llm import LLMClient, build_llm
from app.security import RedactingFilter
from app.tools import build_registry
from app.tools.knowledge_base import KnowledgeBase

logger = logging.getLogger("app.access")


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
    logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs/headers stay out of logs


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    db = Database(settings.database_path)
    db.migrate()
    knowledge_base = KnowledgeBase(settings.knowledge_base_dir)
    registry = build_registry()
    llm = llm or build_llm(settings)
    runner = AgentRunner(db, llm, registry, settings, knowledge_base)

    app = FastAPI(
        title="Self-Learning AI Agent",
        version="1.0.0",
        description="Plans tasks, calls validated tools, remembers user facts and learns from feedback.",
    )
    app.state.services = AppState(settings, db, llm, registry, knowledge_base, runner)

    # Installed before CORS so CORS wraps it: 401/429 responses still carry CORS headers.
    install_access_gate(app, settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Access-Password"],
    )

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        request_id = uuid.uuid4().hex[:8]
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        # Path only: query strings and headers (which may hold secrets) are never logged.
        logger.info("%s %s -> %s (%.0f ms) rid=%s", request.method, request.url.path,
                    response.status_code, elapsed_ms, request_id)
        response.headers["X-Request-ID"] = request_id
        return response

    register_error_handlers(app)
    for router in (
        tasks.router, memories.router, content.documents_router, content.conversations_router,
        content.notes_router, insights.router,
    ):
        app.include_router(router)
    return app


def get_app() -> FastAPI:
    return create_app()
