"""Structured outputs the LLM must produce, validated with Pydantic."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PlannedStep(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=200)
    tool: str | None = None
    args: dict[str, Any] | None = None
    depends_on_previous: bool = False
    rationale: str = Field(default="", max_length=500)


class Plan(BaseModel):
    model_config = ConfigDict(extra="ignore")

    steps: list[PlannedStep] = Field(default_factory=list)
    direct_answer: str | None = Field(default=None, max_length=4000)
