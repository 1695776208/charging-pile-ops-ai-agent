from __future__ import annotations

import asyncio
import logging
import math
import threading
from typing import Any, Optional

import httpx

from app.core.config import get_settings
from app.core.security import CurrentUserContext, DATA_SCOPE_PLATFORM
from app.models.entities import AIKnowledgeBase

logger = logging.getLogger(__name__)
settings = get_settings()

_http_client: Optional[httpx.Client] = None
_milvus_client: Any = None
_lock = threading.Lock()
last_error: str = ""


def _esc(val: str) -> str:
    return str(val or "").replace("\\", "\\\\").replace('"', '\\"')


def _is_finite(vec: list[float]) -> bool:
    return all(v == v and -3.4e38 < v < 3.4e38 for v in vec)


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return vec
    return [v / norm for v in vec]


def _get_http_client() -> httpx.Client:
    """Thread-safe httpx.Client singleton to reuse TLS keep-alive connections."""
    global _http_client
    if _http_client is None:
        with _lock:
            if _http_client is None:
                _http_client = httpx.Client(timeout=settings.EMBEDDING_API_TIMEOUT)
    return _http_client


def _embedding_api_config() -> tuple[str, str, str]:
    base = (settings.EMBEDDING_API_BASE or "").rstrip("/")
    key = (settings.EMBEDDING_API_KEY or "").strip()
    model = (settings.EMBEDDING_API_MODEL or settings.EMBEDDING_MODEL or "BAAI/bge-m3").strip()
    if not key and settings.ZHIPU_API_KEY and settings.EMBEDDING_PROVIDER.lower() == "zhipu":
        base = (settings.ZHIPU_BASE_URL or "https://open.bigmodel.cn/api/paas/v4").rstrip("/")
        key = settings.ZHIPU_API_KEY.strip()
        model = settings.ZHIPU_EMBEDDING_MODEL or "embedding-3"
    return base, key, model


def is_enabled() -> bool:
    backend = (settings.VECTOR_STORE_BACKEND or "local").lower()
    if backend not in ("milvus", "zilliz", "hybrid"):
        return False
    _, key, _ = _embedding_api_config()
    return bool(settings.MILVUS_URI and key)


def _encode_sync(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    if not texts:
        return []
    base, key, model = _embedding_api_config()
    if not key:
        raise RuntimeError("未配置 EMBEDDING_API_KEY")
    url = f"{base}/embeddings"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    client = _get_http_client()

    out: list[list[float]] = []
    step = max(1, min(int(batch_size or 32), 64))
    for start in range(0, len(texts), step):
        batch = texts[start : start + step]
        resp = client.post(
            url,
            headers=headers,
            json={"model": model, "input": batch, "encoding_format": "float"},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"云端 Embedding API 失败 (HTTP {resp.status_code}): {resp.text[:240]}")
        items = sorted(resp.json().get("data") or [], key=lambda x: x.get("index", 0))
        if len(items) != len(batch):
            raise RuntimeError(f"Embedding 返回条数不匹配: expected={len(batch)}, got={len(items)}")
        for item in items:
            raw_vec = [float(x) for x in (item.get("embedding") or [])]
            if len(raw_vec) != settings.EMBEDDING_DIM:
                raise RuntimeError(f"Embedding 维度不匹配: expected={settings.EMBEDDING_DIM}, got={len(raw_vec)}")
            if not _is_finite(raw_vec):
                raise RuntimeError("Embedding 向量含 NaN 或 Inf")
            out.append(_l2_normalize(raw_vec))
    return out


async def encode(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    return await asyncio.to_thread(_encode_sync, texts, batch_size)


def _get_milvus_sync():
    global _milvus_client
    if _milvus_client is None:
        with _lock:
            if _milvus_client is None:
                from pymilvus import MilvusClient

                uri = settings.MILVUS_URI
                is_remote = uri.startswith("https://") or bool(settings.MILVUS_TOKEN)
                kwargs: dict[str, Any] = {"uri": uri, "timeout": 10 if is_remote else 5}
                if settings.MILVUS_TOKEN:
                    kwargs["token"] = settings.MILVUS_TOKEN
                _milvus_client = MilvusClient(**kwargs)
                logger.info("milvus connected: %s (remote=%s)", uri, is_remote)
    return _milvus_client


def reset() -> None:
    global _milvus_client
    with _lock:
        if _milvus_client is not None:
            try:
                _milvus_client.close()
            except Exception:
                pass
            _milvus_client = None


def _ensure_collection_sync() -> None:
    c = _get_milvus_sync()
    col = settings.MILVUS_COLLECTION
    if c.has_collection(col):
        return
    c.create_collection(
        collection_name=col,
        dimension=settings.EMBEDDING_DIM,
        primary_field_name="id",
        id_type="string",
        max_length=128,
        auto_id=False,
        metric_type="COSINE",
        enable_dynamic_field=True,
    )
    logger.info("milvus collection created: %s (dim=%s)", col, settings.EMBEDDING_DIM)


def _doc_rows(doc: AIKnowledgeBase, vectors: list[list[float]], chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    roles = doc.allowed_roles or []
    roles_tag = "," + ",".join(str(r).strip() for r in roles if str(r).strip()) + "," if roles else ""
    doc_status = str(getattr(doc, "status", "active") or "active")
    rows: list[dict[str, Any]] = []
    for ch, vec in zip(chunks, vectors):
        chunk_id = str(ch.get("chunk_id") or "chunk-1")
        pk = f"{doc.id}::{chunk_id}"[:128]
        rows.append(
            {
                "id": pk,
                "vector": vec,
                "doc_id": str(doc.id),
                "doc_code": str(doc.doc_code or ""),
                "title": str(doc.title or ""),
                "category": str(doc.category or ""),
                "version": str(doc.version or "v1.0"),
                "status": doc_status,
                "chunk_id": chunk_id,
                "parent_id": str(ch.get("parent_id") or ""),
                "section_path": str(ch.get("section_path") or doc.title or "")[:500],
                "chunk_type": str(ch.get("chunk_type") or "prose")[:32],
                "text": str(ch.get("text") or "")[:4000],
                "summary": str(doc.summary or "")[:1000],
                "project_id": str(doc.project_id or ""),
                "allowed_roles": roles_tag,
            }
        )
    return rows


def _doc_chunks(doc: AIKnowledgeBase) -> list[dict[str, Any]]:
    chunks = doc.chunks_json or []
    if chunks:
        return [ch for ch in chunks if str(ch.get("text") or "").strip()]
    txt = (doc.content_text or "").strip()
    return [{"chunk_id": "full", "text": txt}] if txt else []


def _upsert_docs_sync(docs: list[AIKnowledgeBase]) -> int:
    global last_error
    try:
        _ensure_collection_sync()
        c = _get_milvus_sync()
        col = settings.MILVUS_COLLECTION

        all_chunks: list[tuple[AIKnowledgeBase, dict[str, Any]]] = []
        embed_texts: list[str] = []
        for doc in docs:
            for ch in _doc_chunks(doc):
                all_chunks.append((doc, ch))
                embed_texts.append(f"{doc.title}\n{doc.category}\n{ch.get('text', '')}"[:2000])

        if not embed_texts:
            last_error = ""
            return 0

        vectors = _encode_sync(embed_texts, batch_size=32)
        rows: list[dict[str, Any]] = []
        for (doc, ch), vec in zip(all_chunks, vectors):
            rows.extend(_doc_rows(doc, [vec], [ch]))

        # Remove stale chunks for updated docs before upsert
        for doc in docs:
            try:
                c.delete(collection_name=col, filter=f'doc_id == "{_esc(doc.id)}"')
            except Exception:
                pass
        c.upsert(collection_name=col, data=rows)
        last_error = ""
        return len(rows)
    except Exception as exc:
        last_error = str(exc)[:240]
        logger.warning("milvus upsert failed: %s", last_error)
        reset()
        raise


def _delete_doc_sync(doc_id: str) -> None:
    global last_error
    try:
        _ensure_collection_sync()
        _get_milvus_sync().delete(
            collection_name=settings.MILVUS_COLLECTION,
            filter=f'doc_id == "{_esc(doc_id)}"',
        )
        last_error = ""
    except Exception as exc:
        last_error = str(exc)[:240]
        logger.warning("milvus delete failed: %s", last_error)
        reset()
        raise


def _rebuild_all_sync(docs: list[AIKnowledgeBase]) -> int:
    global last_error
    try:
        c = _get_milvus_sync()
        col = settings.MILVUS_COLLECTION
        if c.has_collection(col):
            c.drop_collection(col)
        _ensure_collection_sync()
        return _upsert_docs_sync(docs) if docs else 0
    except Exception as exc:
        last_error = str(exc)[:240]
        logger.warning("milvus rebuild failed: %s", last_error)
        reset()
        raise


def _search_sync(
    query: str,
    *,
    limit: int,
    category: Optional[str] = None,
    user: Optional[CurrentUserContext] = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    global last_error
    try:
        _ensure_collection_sync()
        q_vec = _encode_sync([query])[0]
        filters: list[str] = []
        if not include_archived:
            filters.append('(status == "active" or status == "")')
        if category:
            filters.append(f'category == "{_esc(category)}"')
        if user and user.data_scope != DATA_SCOPE_PLATFORM:
            if user.project_id:
                filters.append(f'(project_id == "" or project_id == "{_esc(user.project_id)}")')
            if user.role_code:
                filters.append(f'(allowed_roles == "" or allowed_roles like "%,{_esc(user.role_code)},%")')
        expr = " and ".join(filters) if filters else None

        res = _get_milvus_sync().search(
            collection_name=settings.MILVUS_COLLECTION,
            data=[q_vec],
            limit=limit,
            filter=expr,
            output_fields=[
                "doc_id",
                "doc_code",
                "title",
                "category",
                "version",
                "status",
                "chunk_id",
                "parent_id",
                "section_path",
                "chunk_type",
                "text",
                "summary",
                "project_id",
                "allowed_roles",
            ],
        )
        last_error = ""
        hits: list[dict[str, Any]] = []
        for group in res:
            for item in group:
                entity = item.get("entity", {}) or {}
                hits.append(
                    {
                        "id": str(entity.get("doc_id") or ""),
                        "doc_code": str(entity.get("doc_code") or ""),
                        "title": str(entity.get("title") or ""),
                        "category": str(entity.get("category") or ""),
                        "version": str(entity.get("version") or "v1.0"),
                        "status": str(entity.get("status") or "active"),
                        "chunk_id": str(entity.get("chunk_id") or ""),
                        "parent_id": str(entity.get("parent_id") or ""),
                        "section_path": str(entity.get("section_path") or ""),
                        "chunk_type": str(entity.get("chunk_type") or "prose"),
                        "text": str(entity.get("text") or ""),
                        "summary": str(entity.get("summary") or ""),
                        "project_id": str(entity.get("project_id") or ""),
                        "allowed_roles": str(entity.get("allowed_roles") or ""),
                        "vector_score": max(0.0, min(1.0, round(float(item.get("distance", 0.0)), 4))),
                    }
                )
        return hits
    except Exception as exc:
        last_error = str(exc)[:240]
        logger.warning("milvus search failed: %s", last_error)
        reset()
        raise


def _status_sync() -> dict[str, Any]:
    global last_error
    _, key, model = _embedding_api_config()
    enabled = is_enabled()
    info: dict[str, Any] = {
        "enabled": enabled,
        "backend": settings.VECTOR_STORE_BACKEND,
        "milvus_uri": settings.MILVUS_URI if enabled else "",
        "collection": settings.MILVUS_COLLECTION,
        "embedding_model": model,
        "embedding_dim": settings.EMBEDDING_DIM,
        "embedding_configured": bool(key),
        "vector_weight": settings.RAG_VECTOR_WEIGHT,
        "lexical_weight": settings.RAG_LEXICAL_WEIGHT,
        "ok": False,
        "row_count": 0,
        "last_error": last_error,
    }
    if not enabled:
        return info
    try:
        c = _get_milvus_sync()
        col = settings.MILVUS_COLLECTION
        has_col = c.has_collection(col)
        info["has_collection"] = has_col
        if has_col:
            rows = c.query(collection_name=col, filter='doc_id != ""', output_fields=["id"])
            info["row_count"] = len(rows or [])
        info["ok"] = True
        last_error = ""
        info["last_error"] = ""
    except Exception as exc:
        last_error = str(exc)[:240]
        info["last_error"] = last_error
        reset()
    return info


async def upsert_doc(doc: AIKnowledgeBase) -> int:
    return await asyncio.to_thread(_upsert_docs_sync, [doc])


async def delete_doc(doc_id: str) -> None:
    await asyncio.to_thread(_delete_doc_sync, doc_id)


async def rebuild_all(docs: list[AIKnowledgeBase]) -> int:
    return await asyncio.to_thread(_rebuild_all_sync, docs)


async def search(
    query: str,
    *,
    limit: int = 12,
    category: Optional[str] = None,
    user: Optional[CurrentUserContext] = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    return await asyncio.to_thread(
        _search_sync,
        query,
        limit=limit,
        category=category,
        user=user,
        include_archived=include_archived,
    )


async def status() -> dict[str, Any]:
    return await asyncio.to_thread(_status_sync)
