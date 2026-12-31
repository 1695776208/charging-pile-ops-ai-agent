"""Cloud Cross-Encoder Reranker (`BAAI/bge-reranker-v2-m3`) with zero-GPU footprint
and automatic fallback when disabled or unreachable.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_http_client: Optional[httpx.Client] = None
_lock = threading.Lock()
last_error: str = ""


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None:
        with _lock:
            if _http_client is None:
                _http_client = httpx.Client(timeout=float(getattr(settings, "RAG_RERANK_TIMEOUT", 10.0) or 10.0))
    return _http_client


def _rerank_config() -> tuple[str, str, str]:
    base = (getattr(settings, "RAG_RERANK_API_BASE", "") or settings.EMBEDDING_API_BASE or "").rstrip("/")
    # SiliconFlow shares one API key for both bge-m3 and bge-reranker-v2-m3
    key = (getattr(settings, "RAG_RERANK_API_KEY", "") or settings.EMBEDDING_API_KEY or "").strip()
    model = (getattr(settings, "RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3") or "BAAI/bge-reranker-v2-m3").strip()
    return base, key, model


def is_enabled() -> bool:
    if not bool(getattr(settings, "RAG_RERANK_ENABLED", True)):
        return False
    base, key, _ = _rerank_config()
    return bool(base and key)


def _rerank_sync(query: str, documents: list[str], top_n: int) -> Optional[list[tuple[int, float]]]:
    """Return list of (original_index, relevance_score) sorted desc, or None on failure."""
    global last_error
    if not documents or not is_enabled():
        return None
    base, key, model = _rerank_config()
    url = f"{base}/rerank"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "query": query,
        "documents": [d[:2000] for d in documents],
        "top_n": min(len(documents), max(1, top_n)),
        "return_documents": False,
    }
    try:
        resp = _get_http_client().post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            logger.warning("Cloud reranker failed: %s", last_error)
            return None
        results = resp.json().get("results") or []
        scored: list[tuple[int, float]] = []
        for item in results:
            idx = int(item.get("index", -1))
            score = float(item.get("relevance_score", 0.0))
            if 0 <= idx < len(documents):
                scored.append((idx, round(score, 4)))
        if not scored:
            return None
        scored.sort(key=lambda pair: pair[1], reverse=True)
        last_error = ""
        return scored
    except Exception as exc:
        last_error = str(exc)[:200]
        logger.warning("Cloud reranker exception (falling back to RRF): %s", last_error)
        return None


async def rerank(query: str, documents: list[str], top_n: int = 8) -> Optional[list[tuple[int, float]]]:
    return await asyncio.to_thread(_rerank_sync, query, documents, top_n)
