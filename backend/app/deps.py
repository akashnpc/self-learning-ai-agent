"""Shared application state, injected into routers via `request.app.state`."""

import threading
from dataclasses import dataclass, field

from fastapi import Request

from app.agent.runner import AgentRunner
from app.config import Settings
from app.db import Database
from app.llm import LLMClient
from app.tools.base import ToolRegistry
from app.tools.knowledge_base import KnowledgeBase


@dataclass
class AppState:
    settings: Settings
    db: Database
    llm: LLMClient
    registry: ToolRegistry
    knowledge_base: KnowledgeBase
    runner: AgentRunner
    eval_lock: threading.Lock = field(default_factory=threading.Lock)


def get_state(request: Request) -> AppState:
    return request.app.state.services
