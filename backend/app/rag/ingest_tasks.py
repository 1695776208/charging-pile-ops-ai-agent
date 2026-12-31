"""Async Knowledge Document Ingestion Task State Machine & Bounded Concurrency Pool.

Solves large-PDF gateway timeout (504) during MinerU Cloud v4 parsing + embedding,
and supports multi-file concurrent batch ingestion:
  POST /api/v1/ai/knowledge/upload-async
  POST /api/v1/ai/knowledge/upload-batch-async
    -> SHA-256 instant deduplication check (DB + in-batch dedup)
    -> Create AIKnowledgeIngestTask rows (status='queued', progress=5)
    -> Dispatch concurrently via asyncio.create_task + bounded Semaphore worker pool
    -> Return HTTP 202 + batch_id + tasks in ~20ms
  Background worker transitions:
    queued (5%) -> parsing (25%) -> chunking (60%) -> indexing (85%) -> active (100%) | deduplicated | failed
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections import OrderedDict
from datetime import datetime
from typing import Any, Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.entities import AIKnowledgeBase, AIKnowledgeIngestTask
from app.rag.engine import prepare_document_index_fields, rag_engine
from app.rag.parser import parse_document_structured

logger = logging.getLogger(__name__)

# Bounded worker pool state (protects downstream MinerU / SiliconFlow / Zilliz from burst overload)
_MAX_META_ENTRIES = 256
_TASK_RUNTIME_META: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
_RUNNING_TASKS: set[asyncio.Task[Any]] = set()
_ACTIVE_WORKER_SLOTS: set[int] = set()
_PENDING_COUNT: int = 0
_POOL_SEMAPHORE: Optional[asyncio.Semaphore] = None
_POOL_SEMAPHORE_LOOP: Optional[asyncio.AbstractEventLoop] = None
_DB_WRITE_LOCK: Optional[asyncio.Lock] = None
_DB_WRITE_LOCK_LOOP: Optional[asyncio.AbstractEventLoop] = None


def _get_pool_semaphore() -> asyncio.Semaphore:
    global _POOL_SEMAPHORE, _POOL_SEMAPHORE_LOOP
    loop = asyncio.get_running_loop()
    if _POOL_SEMAPHORE is None or _POOL_SEMAPHORE_LOOP is not loop:
        _POOL_SEMAPHORE = asyncio.Semaphore(max(1, int(getattr(get_settings(), "RAG_INGEST_MAX_CONCURRENCY", 4))))
        _POOL_SEMAPHORE_LOOP = loop
    return _POOL_SEMAPHORE


def _get_db_write_lock() -> asyncio.Lock:
    global _DB_WRITE_LOCK, _DB_WRITE_LOCK_LOOP
    loop = asyncio.get_running_loop()
    if _DB_WRITE_LOCK is None or _DB_WRITE_LOCK_LOOP is not loop:
        _DB_WRITE_LOCK = asyncio.Lock()
        _DB_WRITE_LOCK_LOOP = loop
    return _DB_WRITE_LOCK


def register_task_meta(task_id: str, **fields: Any) -> None:
    meta = _TASK_RUNTIME_META.get(task_id, {})
    meta.update({k: v for k, v in fields.items() if v is not None})
    _TASK_RUNTIME_META[task_id] = meta
    _TASK_RUNTIME_META.move_to_end(task_id)
    while len(_TASK_RUNTIME_META) > _MAX_META_ENTRIES:
        _TASK_RUNTIME_META.popitem(last=False)


def get_task_batch_id(task_id: str) -> Optional[str]:
    return _TASK_RUNTIME_META.get(task_id, {}).get("batch_id")


def get_ingest_pool_stats() -> dict[str, Any]:
    max_conc = max(1, int(getattr(get_settings(), "RAG_INGEST_MAX_CONCURRENCY", 4)))
    return {
        "max_concurrency": max_conc,
        "active_workers": len(_ACTIVE_WORKER_SLOTS),
        "pending_count": max(0, _PENDING_COUNT),
        "queue_backend": "asyncio_bounded_pool",
        "distributed_ready": True,
        "distributed_broker": "Celery + Redis / RabbitMQ (生产可横向扩多 Worker 节点)",
    }


def _acquire_worker_slot() -> int:
    max_conc = max(1, int(getattr(get_settings(), "RAG_INGEST_MAX_CONCURRENCY", 4)))
    for slot in range(1, max_conc + 1):
        if slot not in _ACTIVE_WORKER_SLOTS:
            _ACTIVE_WORKER_SLOTS.add(slot)
            return slot
    slot = len(_ACTIVE_WORKER_SLOTS) + 1
    _ACTIVE_WORKER_SLOTS.add(slot)
    return slot


def _release_worker_slot(slot: int) -> None:
    _ACTIVE_WORKER_SLOTS.discard(slot)


def serialize_ingest_task(task: AIKnowledgeIngestTask) -> dict[str, Any]:
    meta = _TASK_RUNTIME_META.get(task.id, {})
    elapsed_ms: Optional[int] = None
    if task.created_at:
        end_dt = task.finished_at or datetime.utcnow()
        elapsed_ms = max(0, int((end_dt - task.created_at).total_seconds() * 1000))
    return {
        "task_id": task.id,
        "batch_id": meta.get("batch_id"),
        "worker_slot": meta.get("worker_slot"),
        "file_size_kb": meta.get("file_size_kb"),
        "elapsed_ms": elapsed_ms,
        "filename": task.filename,
        "title": task.title,
        "category": task.category,
        "dept_scope": task.dept_scope,
        "file_url": task.file_url,
        "content_hash": task.content_hash,
        "status": task.status,
        "progress": task.progress,
        "stage_message": task.stage_message,
        "doc_id": task.doc_id,
        "doc_code": task.doc_code,
        "parser_engine": task.parser_engine,
        "parent_chunk_count": task.parent_chunk_count,
        "chunk_count": task.chunk_count,
        "table_count": task.table_count,
        "vector_synced": task.vector_synced,
        "error_message": task.error_message,
        "poll_url": f"/api/v1/ai/knowledge/tasks/{task.id}",
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }


async def _update_task(
    db: AsyncSession,
    task: AIKnowledgeIngestTask,
    *,
    status: str,
    progress: int,
    stage_message: str,
    **extra: Any,
) -> None:
    async with _get_db_write_lock():
        task.status = status
        task.progress = progress
        task.stage_message = stage_message
        for k, v in extra.items():
            setattr(task, k, v)
        task.updated_at = datetime.utcnow()
        await db.commit()


async def run_knowledge_ingest_task(
    task_id: str,
    *,
    raw_bytes: bytes,
    filename: str,
    doc_title: str,
    category: str,
    dept_scope: str,
    file_url: str,
    uploaded_by: Optional[str],
    allowed_roles: Optional[list[str]] = None,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
) -> dict[str, Any]:
    """Execute document parsing, parent-child chunking, DB persistence, and vector sync asynchronously."""
    global _PENDING_COUNT
    _PENDING_COUNT += 1
    sem = _get_pool_semaphore()
    slot: Optional[int] = None
    try:
        async with sem:
            _PENDING_COUNT = max(0, _PENDING_COUNT - 1)
            slot = _acquire_worker_slot()
            worker_label = f"Worker-{slot}"
            register_task_meta(task_id, worker_slot=worker_label)

            async with session_factory() as db:
                task = (
                    await db.execute(select(AIKnowledgeIngestTask).where(AIKnowledgeIngestTask.id == task_id))
                ).scalar_one_or_none()
                if not task:
                    logger.warning("Knowledge ingest task %s not found", task_id)
                    return {"ok": False, "error": "task_not_found"}

                try:
                    # Stage 1: Parsing (MinerU Cloud v4 / pdfplumber / python-docx / openpyxl) off event loop
                    await _update_task(
                        db,
                        task,
                        status="parsing",
                        progress=25,
                        stage_message=f"[{worker_label}] 正在调用结构化解析器提取文档文本与复杂表格...",
                    )
                    parsed = await asyncio.to_thread(parse_document_structured, filename, raw_bytes)

                    # Stage 2: Parent-Child Chunking + Table Header Injection
                    await _update_task(
                        db,
                        task,
                        status="chunking",
                        progress=60,
                        stage_message=f"[{worker_label}] 解析完成 ({parsed.parser_engine})，正在执行父子切块与表头注入...",
                        parser_engine=parsed.parser_engine,
                        table_count=parsed.table_count,
                    )
                    fields = await asyncio.to_thread(
                        prepare_document_index_fields,
                        title=doc_title,
                        content_markdown=parsed.content_markdown,
                        filename=filename,
                        raw_bytes=raw_bytes,
                        parser_engine=parsed.parser_engine,
                    )

                    # Stage 3: Atomic dedup check + DB insert under write lock (guards SQLite concurrent commits)
                    async with _get_db_write_lock():
                        dup = (
                            await db.execute(
                                select(AIKnowledgeBase).where(
                                    AIKnowledgeBase.content_hash == fields["content_hash"],
                                    AIKnowledgeBase.status == "active",
                                )
                            )
                        ).scalar_one_or_none()
                        if dup:
                            task.status = "deduplicated"
                            task.progress = 100
                            task.stage_message = f"[{worker_label}] 检测到相同内容文档已在库中生效，已自动幂等去重"
                            task.doc_id = dup.id
                            task.doc_code = dup.doc_code
                            task.parser_engine = dup.parser_engine
                            task.parent_chunk_count = len(getattr(dup, "parent_chunks_json", None) or [])
                            task.chunk_count = len(dup.chunks_json or [])
                            task.finished_at = datetime.utcnow()
                            task.updated_at = datetime.utcnow()
                            await db.commit()
                            return serialize_ingest_task(task)

                        task.status = "indexing"
                        task.progress = 85
                        task.stage_message = f"[{worker_label}] 正在写入知识库并同步 Zilliz 向量索引与 BM25 缓存..."
                        task.parent_chunk_count = len(fields["parent_chunks_json"])
                        task.chunk_count = len(fields["chunks_json"])
                        task.updated_at = datetime.utcnow()

                        cnt = (await db.execute(select(func.count(AIKnowledgeBase.id)))).scalar() or 0
                        uniq_suffix = uuid.uuid4().hex[:4].upper()
                        doc = AIKnowledgeBase(
                            doc_code=f"KB-AS-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:03d}-{uniq_suffix}",
                            title=doc_title,
                            category=category,
                            file_type=parsed.file_type,
                            file_url=file_url,
                            content_text=fields["content_text"],
                            summary=fields["summary"],
                            chunks_json=fields["chunks_json"],
                            parent_chunks_json=fields["parent_chunks_json"],
                            content_hash=fields["content_hash"],
                            parser_engine=fields["parser_engine"],
                            status="active",
                            dept_scope=dept_scope,
                            allowed_roles=allowed_roles
                            or ["ROLE_PLATFORM_ADMIN", "ROLE_PROJECT_ADMIN", "ROLE_STATION_ADMIN", "ROLE_FIELD_STAFF"],
                            uploaded_by=uploaded_by,
                        )
                        db.add(doc)
                        await db.commit()
                        await db.refresh(doc)

                    # Vector sync runs concurrently outside the DB write lock
                    vector_synced = await rag_engine.sync_doc(doc)
                    rag_engine.invalidate_cache()

                    await _update_task(
                        db,
                        task,
                        status="active",
                        progress=100,
                        stage_message=f"[{worker_label}] 解析、父子切块与向量索引同步完成，文档已生效",
                        doc_id=doc.id,
                        doc_code=doc.doc_code,
                        vector_synced=vector_synced,
                        finished_at=datetime.utcnow(),
                    )
                    return serialize_ingest_task(task)

                except Exception as exc:
                    logger.exception("Async knowledge ingest task %s failed: %s", task_id, exc)
                    try:
                        await db.rollback()
                        task_retry = (
                            await db.execute(select(AIKnowledgeIngestTask).where(AIKnowledgeIngestTask.id == task_id))
                        ).scalar_one_or_none()
                        if task_retry:
                            await _update_task(
                                db,
                                task_retry,
                                status="failed",
                                progress=100,
                                stage_message=f"[{worker_label}] 入库失败：{str(exc)[:160]}",
                                error_message=str(exc)[:500],
                                finished_at=datetime.utcnow(),
                            )
                            return serialize_ingest_task(task_retry)
                    except Exception:
                        pass
                    return {"task_id": task_id, "status": "failed", "error_message": str(exc)[:500]}
    finally:
        if slot is not None:
            _release_worker_slot(slot)
        else:
            _PENDING_COUNT = max(0, _PENDING_COUNT - 1)


def dispatch_knowledge_ingest_task(
    task_id: str,
    *,
    raw_bytes: bytes,
    filename: str,
    doc_title: str,
    category: str,
    dept_scope: str,
    file_url: str,
    uploaded_by: Optional[str],
    allowed_roles: Optional[list[str]] = None,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
) -> asyncio.Task[Any]:
    """Schedule a knowledge ingest task onto the event loop for true concurrent execution."""
    t = asyncio.create_task(
        run_knowledge_ingest_task(
            task_id,
            raw_bytes=raw_bytes,
            filename=filename,
            doc_title=doc_title,
            category=category,
            dept_scope=dept_scope,
            file_url=file_url,
            uploaded_by=uploaded_by,
            allowed_roles=allowed_roles,
            session_factory=session_factory,
        )
    )
    _RUNNING_TASKS.add(t)
    t.add_done_callback(_RUNNING_TASKS.discard)
    return t
