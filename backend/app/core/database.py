from __future__ import annotations

import uuid
from typing import Any, AsyncGenerator

from sqlalchemy import JSON, String, TypeDecorator, event
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class GUID(TypeDecorator):
    """Platform-independent UUID type: native PostgreSQL UUID, CHAR(36) on SQLite."""

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PGUUID(as_uuid=False))
        return dialect.type_descriptor(String(36))

    def process_bind_param(self, value: Any, dialect):
        if value is None:
            return None
        return str(uuid.UUID(str(value)))

    def process_result_value(self, value: Any, dialect):
        if value is None:
            return None
        return str(value)


JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str) -> AsyncEngine:
    connect_args = {}
    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "future": True,
    }
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        engine_kwargs["connect_args"] = connect_args
    else:
        engine_kwargs["pool_size"] = 20
        engine_kwargs["max_overflow"] = 40
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["pool_recycle"] = 1800

    eng = create_async_engine(database_url, **engine_kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(eng.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return eng


settings = get_settings()
engine: AsyncEngine = _build_engine(settings.DATABASE_URL)
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


def reconfigure_database(database_url: str) -> None:
    """Allow tests to switch to an isolated database cleanly."""
    global engine, AsyncSessionLocal
    engine = _build_engine(database_url)
    AsyncSessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
        autocommit=False,
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db() -> None:
    import app.models  # noqa: F401 - register all ORM models
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Lightweight additive migration for existing SQLite / PostgreSQL databases
        dialect = conn.dialect.name
        new_kb_cols = [
            ("parent_chunks_json", "JSON" if dialect == "sqlite" else "JSONB", "'[]'"),
            ("content_hash", "VARCHAR(64)", "NULL"),
            ("parser_engine", "VARCHAR(64)", "'native_markdown'"),
            ("status", "VARCHAR(24)", "'active'"),
        ]
        existing_cols: set[str] = set()
        if dialect == "sqlite":
            res = await conn.execute(text("PRAGMA table_info(ai_knowledge_base)"))
            existing_cols = {str(r[1]) for r in res.fetchall()}
        else:
            res = await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'ai_knowledge_base'"
                )
            )
            existing_cols = {str(r[0]) for r in res.fetchall()}

        for col_name, col_type, col_default in new_kb_cols:
            if col_name not in existing_cols:
                default_sql = "" if col_default == "NULL" else f" DEFAULT {col_default}"
                await conn.execute(
                    text(f"ALTER TABLE ai_knowledge_base ADD COLUMN {col_name} {col_type}{default_sql}")
                )

        # Lightweight additive migration for ai_chat_session (sliding window + rolling summary compression)
        new_sess_cols = [
            ("memory_summary", "TEXT", "''"),
            ("compressed_msg_count", "INTEGER", "0"),
        ]
        existing_sess_cols: set[str] = set()
        if dialect == "sqlite":
            res_s = await conn.execute(text("PRAGMA table_info(ai_chat_session)"))
            existing_sess_cols = {str(r[1]) for r in res_s.fetchall()}
        else:
            res_s = await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'ai_chat_session'"
                )
            )
            existing_sess_cols = {str(r[0]) for r in res_s.fetchall()}

        for col_name, col_type, col_default in new_sess_cols:
            if col_name not in existing_sess_cols:
                await conn.execute(
                    text(f"ALTER TABLE ai_chat_session ADD COLUMN {col_name} {col_type} DEFAULT {col_default}")
                )

        # Ensure production composite indexes exist on pre-existing databases
        composite_indexes = [
            "CREATE INDEX IF NOT EXISTS ix_wo_created_id ON work_order (created_at, id)",
            "CREATE INDEX IF NOT EXISTS ix_wo_proj_status_created_id ON work_order (project_id, status, created_at, id)",
            "CREATE INDEX IF NOT EXISTS ix_wo_inspector_status_created ON work_order (inspector_id, status, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_wo_station_created ON work_order (station_id, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_subtask_assignee_plan_status ON work_order_subtask (assignee_id, plan_date, status)",
            "CREATE INDEX IF NOT EXISTS ix_subtask_wo_status ON work_order_subtask (work_order_id, status)",
            "CREATE INDEX IF NOT EXISTS ix_fault_proj_status_created ON fault_report (project_id, status, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_fault_station_level_created ON fault_report (station_id, fault_level, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_msg_user_read_created ON message (user_id, is_read, created_at)",
        ]
        for idx_sql in composite_indexes:
            await conn.execute(text(idx_sql))
