"""Persistent LangGraph Checkpointer factory for Charging Ops AI Agent.

Supports:
  - Production PostgreSQL (`POSTGRES_CHECKPOINT_URI`) via `AsyncPostgresSaver`
  - Local / 2C2G SQLite (`DATABASE_URL` sqlite) via `AsyncSqliteSaver` (WAL-mode disk file)
  - Automatic event-loop awareness so FastAPI TestClient / pytest / Uvicorn workers
    always bind cleanly without cross-loop connection leaks.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Optional

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.core import database
from app.core.config import BASE_DIR, get_settings

logger = logging.getLogger(__name__)


def resolve_checkpoint_target() -> tuple[str, str]:
    """Return `(backend, location)` based on active settings / reconfigured DB URL."""
    settings = get_settings()
    pg_uri = (getattr(settings, "POSTGRES_CHECKPOINT_URI", "") or "").strip()
    if pg_uri.startswith(("postgres://", "postgresql://")):
        return "postgres", pg_uri

    # Follow current SQLAlchemy engine URL so tests using `reconfigure_database()` get
    # an isolated checkpoint file in the same temp directory.
    active_url = str(database.engine.url)
    if active_url.startswith("sqlite"):
        db_file = database.engine.url.database or ""
        if db_file and db_file != ":memory:":
            p = Path(db_file)
            ckpt_path = p.with_name(f"{p.stem}_checkpoints.db")
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            return "sqlite", ckpt_path.as_posix()
        # Fallback for in-memory SQLite
        default_path = BASE_DIR / "data" / "charging_ops_checkpoints.db"
        default_path.parent.mkdir(parents=True, exist_ok=True)
        return "sqlite", default_path.as_posix()

    # Non-sqlite DB without explicit POSTGRES_CHECKPOINT_URI -> durable local sqlite file
    default_path = BASE_DIR / "data" / "charging_ops_checkpoints.db"
    default_path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite", default_path.as_posix()


class PersistentCheckpointerManager:
    """Manages an event-loop-safe persistent LangGraph Checkpointer."""

    def __init__(self) -> None:
        self._saver: Any = None
        self._conn: Any = None
        self._pg_cm: Any = None
        self._loop_id: Optional[int] = None
        self._target: Optional[tuple[str, str]] = None
        self._backend: str = "uninitialized"

    async def get_saver(self) -> Any:
        loop = asyncio.get_running_loop()
        target = resolve_checkpoint_target()

        if self._saver is not None and self._loop_id == id(loop) and self._target == target:
            return self._saver

        # Close previous saver cleanly if target or loop changed
        await self.close()

        backend, location = target
        if backend == "postgres":
            try:
                from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # type: ignore

                cm = AsyncPostgresSaver.from_conn_string(location)
                saver = await cm.__aenter__()
                await saver.setup()
                self._pg_cm = cm
                self._saver = saver
                self._backend = "postgres"
                self._loop_id = id(loop)
                self._target = target
                logger.info("LangGraph persistent checkpointer ready (AsyncPostgresSaver)")
                return self._saver
            except Exception as exc:
                logger.warning("AsyncPostgresSaver init failed, falling back to SQLite saver: %s", exc)
                fallback_path = (BASE_DIR / "data" / "charging_ops_checkpoints.db").as_posix()
                backend, location = "sqlite", fallback_path

        conn = await aiosqlite.connect(location)
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA synchronous=NORMAL")
        await conn.commit()
        saver = AsyncSqliteSaver(conn)
        await saver.setup()
        self._conn = conn
        self._saver = saver
        self._backend = "sqlite"
        self._loop_id = id(loop)
        self._target = (backend, location)
        logger.info("LangGraph persistent checkpointer ready (AsyncSqliteSaver: %s)", location)
        return self._saver

    async def close(self) -> None:
        if self._pg_cm is not None:
            try:
                await self._pg_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._pg_cm = None
        if self._conn is not None:
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        self._saver = None
        self._loop_id = None
        self._target = None

    def status(self) -> dict[str, Any]:
        backend, location = self._target or resolve_checkpoint_target()
        return {
            "persistent": True,
            "backend": self._backend if self._saver is not None else backend,
            "location": location if backend == "sqlite" else "postgresql://***",
            "initialized": self._saver is not None,
        }
