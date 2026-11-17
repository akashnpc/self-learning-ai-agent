"""Read-only local knowledge base built from the markdown files in backend/knowledge_base.

Topics are addressed by id (file stem) from an index built at startup, so no
user- or model-supplied string is ever used to build a file path.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from app.text import BM25, tokenize
from app.tools.base import StrictArgs, Tool, ToolContext, ToolResult, ToolValidationError

MAX_READ_CHARS = 4000


@dataclass
class Section:
    topic_id: str
    title: str
    heading: str
    text: str


@dataclass
class Topic:
    id: str
    title: str
    text: str
    sections: list[Section]


class KnowledgeBase:
    def __init__(self, directory: str | Path):
        self.topics: dict[str, Topic] = {}
        self._sections: list[Section] = []
        self._index: BM25 | None = None
        path = Path(directory)
        if path.is_dir():
            for file in sorted(path.glob("*.md")):
                self._load(file)
        self._index = BM25([tokenize(f"{s.title} {s.heading} {s.text}") for s in self._sections])

    def _load(self, file: Path) -> None:
        text = file.read_text(encoding="utf-8").strip()
        topic_id = re.sub(r"[^a-z0-9_-]", "_", file.stem.lower())
        title_match = re.match(r"#\s+(.+)", text)
        title = title_match.group(1).strip() if title_match else topic_id
        sections: list[Section] = []
        for block in re.split(r"\n(?=#{2,3}\s)", text):
            block = block.strip()
            heading_match = re.match(r"#{1,3}\s+(.+)", block)
            heading = heading_match.group(1).strip() if heading_match else title
            sections.append(Section(topic_id, title, heading, block))
        self.topics[topic_id] = Topic(topic_id, title, text, sections)
        self._sections.extend(sections)

    def list_topics(self) -> list[dict[str, str]]:
        return [{"id": t.id, "title": t.title} for t in self.topics.values()]

    def search(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        if not self._sections or self._index is None:
            return []
        scores = self._index.scores(tokenize(query))
        hits = sorted(
            ((s, sec) for s, sec in zip(scores, self._sections) if s > 0), key=lambda x: -x[0]
        )
        return [
            {"topic_id": sec.topic_id, "title": sec.title, "section": sec.heading,
             "text": sec.text[:MAX_READ_CHARS], "score": round(s, 3)}
            for s, sec in hits[:limit]
        ]

    def read(self, topic_id: str) -> Topic | None:
        return self.topics.get(topic_id)


class KnowledgeBaseArgs(StrictArgs):
    action: Literal["list", "search", "read"] = Field(
        description="list: show topics. search: find passages for `query`. read: return a whole topic by `topic_id`."
    )
    query: str | None = Field(default=None, max_length=200)
    topic_id: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9_-]+$")
    limit: int = Field(default=3, ge=1, le=5)

    @model_validator(mode="after")
    def _check_required(self) -> "KnowledgeBaseArgs":
        if self.action == "search" and not self.query:
            raise ValueError("action 'search' requires: query")
        if self.action == "read" and not self.topic_id:
            raise ValueError("action 'read' requires: topic_id")
        return self


def _run(args: KnowledgeBaseArgs, ctx: ToolContext) -> ToolResult:
    kb: KnowledgeBase = ctx.extras["knowledge_base"]
    if args.action == "list":
        topics = kb.list_topics()
        return ToolResult({"topics": topics}, f"{len(topics)} topics: " + ", ".join(t["id"] for t in topics))
    if args.action == "search":
        hits = kb.search(args.query or "", args.limit)
        summary = (
            "Found: " + "; ".join(f"{h['title']} / {h['section']}" for h in hits)
            if hits else "No matching knowledge-base passages"
        )
        return ToolResult({"results": hits}, summary)
    topic = kb.read(args.topic_id or "")
    if topic is None:
        known = ", ".join(kb.topics) or "none"
        raise ToolValidationError(f"Unknown topic_id. Known topics: {known}")
    return ToolResult({"topic_id": topic.id, "title": topic.title, "text": topic.text[:MAX_READ_CHARS]},
                      f"Read topic '{topic.title}'")


knowledge_base_tool = Tool(
    name="knowledge_base",
    description="Look up facts in the built-in, read-only local knowledge base (study techniques, unit conversions, writing tips, this app's FAQ).",
    args_model=KnowledgeBaseArgs,
    handler=_run,
)
