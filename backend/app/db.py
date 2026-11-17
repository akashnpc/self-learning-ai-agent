"""SQLite access and a tiny forward-only migration runner.

Migrations are plain SQL files in app/migrations named NNN_description.sql.
Each file is applied once, in order, and recorded in `schema_migrations`.
"""

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Short-lived connection; commits on success, rolls back on error."""
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self) -> list[str]:
        """Apply pending migrations; returns the names that were applied."""
        applied: list[str] = []
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
            for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if file.name in done:
                    continue
                conn.executescript(file.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (file.name,))
                applied.append(file.name)
                logger.info("applied migration %s", file.name)
        return applied
