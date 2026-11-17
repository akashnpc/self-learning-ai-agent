"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # LLM provider
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"  # Groq retires models; see console.groq.com/docs/models
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 3

    # Storage
    database_path: str = str(BACKEND_DIR / "data" / "agent.db")
    knowledge_base_dir: str = str(BACKEND_DIR / "knowledge_base")

    # Agent limits
    max_task_chars: int = 2000
    max_plan_steps: int = 8
    max_step_retries: int = 2
    max_llm_calls_per_task: int = 30
    task_timeout_seconds: float = 180.0
    retry_backoff_seconds: float = 0.5

    # Server
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    # Optional shared password protecting every /api route except /api/health (see app/access.py).
    # Leave empty for local use; set it on any deployment reachable from the internet.
    access_password: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
