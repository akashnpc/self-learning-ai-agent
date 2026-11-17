from app.tools.base import ToolRegistry
from app.tools.calculator import calculator_tool
from app.tools.datetime_tool import datetime_tool
from app.tools.documents_tool import search_documents_tool
from app.tools.knowledge_base import knowledge_base_tool
from app.tools.memory_tool import save_memory_tool
from app.tools.notes_tool import notes_tool


def build_registry() -> ToolRegistry:
    """The fixed allow-list of tools the agent may use."""
    registry = ToolRegistry()
    for tool in (
        calculator_tool,
        datetime_tool,
        search_documents_tool,
        knowledge_base_tool,
        notes_tool,
        save_memory_tool,
    ):
        registry.register(tool)
    return registry
