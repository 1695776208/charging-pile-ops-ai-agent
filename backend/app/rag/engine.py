"""Enterprise RAG 2.5 / V3 Knowledge Engine.

Pipeline:
  Offline ingest:
    parse_document_structured (MinerU Cloud v4 -> pdfplumber table MD -> pypdf)
    -> build_parent_child_chunks (Markdown heading tree + table header injection + breadcrumbs)
    -> MySQL/SQLite (parent_chunks_json + chunks_json + content_hash + status)
    -> Milvus/Zilliz Cloud (child vectors + RBAC/version metadata)

  Online search (V3 Latency & Concurrency Optimizations):
    0. Short-TTL Hot Query Cache (auto-invalidated on any KB mutation)
    1. In-Memory Fingerprinted BM25Okapi Index Cache (95ms -> ~2ms, zero per-query rebuild)
    2. Adaptive RAG Routing:
       - Fast Path (exact unique fault/part/protocol code, single-hop): 2ms cached BM25 hit ->
         skip cloud vector & rerank -> direct Parent Back-Fetch (<10ms!)
       - Slow Path (colloquial / multi-hop / Near-OOD / general):
         asyncio.gather(BM25 in thread, Milvus/Zilliz Dense BGE-M3)
         -> RRF (k=60)
         -> Pruned Top-8 / 1000-char Cloud Cross-Encoder Rerank (BAAI/bge-reranker-v2-m3)
         -> Calibrated Refusal Gate (0.15)
         -> Document-Diversified Top-K + Parent Chunk Back-Fetch
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Any, Optional

import jieba
from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import CurrentUserContext, DATA_SCOPE_PLATFORM
from app.models.entities import AIKnowledgeBase
from app.rag import reranker, vector_store
from app.rag.chunker import build_parent_child_chunks
from app.rag.parser import ParsedDocument, compute_content_hash, parse_document_structured

logger = logging.getLogger(__name__)
settings = get_settings()

# Suppress noisy jieba init logs
jieba.setLogLevel(logging.WARNING)

# Technical codes, standards, units, fault IDs that must NEVER be split apart
_CODE_TOKEN_RE = re.compile(
    r"(?:gb/t\s*\d+(?:\.\d+)?(?:-\d{4})?"
    r"|nb/t\s*\d+(?:\.\d+)?"
    r"|(?:dc|pcs|pv|lc|sp|kb|cem|bem)-[a-z0-9]+"
    r"|[a-z]{1,4}\d{2,4}"
    r"|\d+(?:\.\d+)?\s*(?:ω/v|kω|mω|mΩ|kΩ|Ω|mpa|μs/cm|kwh|kw|mv|kv|v|a|℃|cm|mm|m|分钟|小时|天|秒|米))",
    re.IGNORECASE,
)
_EXACT_CODE_RE = re.compile(
    r"\b(?:(?:dc|pcs|pv|lc|sp|kb|cem|bem)-[a-z0-9]+|e\d{2,3}|gb/t\s*\d+(?:\.\d+)?|nb/t\s*\d+)\b",
    re.IGNORECASE,
)
# Globally unique asset/fault/spare-part/protocol identifiers eligible for Adaptive Fast Path
_UNIQUE_CODE_RE = re.compile(
    r"\b(?:dc|pcs|pv|lc|sp|cem|bem)-[a-z0-9]+\b",
    re.IGNORECASE,
)
_MULTI_HOP_CONNECTOR_RE = re.compile(
    r"(?:同时|顺便|以及|并且|还要|分别|怎么买|哪款备件|什么备件|换什么|要换|搭配|配套|关联)"
)
_CROSS_DOC_FROM_FAULT_RE = re.compile(
    r"(?:备件|配件|库存|底价|采购|单价|工作票|签发|LOTO|质保|保修|套利|电价|扣款)",
    re.IGNORECASE,
)
_STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "或", "及", "对", "中", "为", "有", "吗", "呢", "啊", "吧",
    "什么", "怎么", "如何", "多少", "哪些", "请问", "一下", "可以", "需要", "应该", "一般", "如果",
}


@dataclass(slots=True)
class _BM25Snapshot:
    bm25: BM25Okapi
    entries: list[dict[str, Any]]
    chunk_count: int
    built_at: float


def _tokenize_zh_en(text: str) -> list[str]:
    """Precision tokenizer for industrial Chinese + technical codes/fault IDs."""
    raw = (text or "").lower().strip()
    if not raw:
        return []
    tokens: list[str] = []
    # 1. Extract intact domain codes & standards first (+ OCR 0/O resilient alias e.g. BEM-CRMOO <-> BEM-CRM00)
    for m in _CODE_TOKEN_RE.finditer(raw):
        tok = re.sub(r"\s+", "", m.group(0))
        if tok:
            tokens.append(tok)
            if "-" in tok and ("o" in tok or "0" in tok):
                prefix, suffix = tok.split("-", 1)
                norm_suffix = re.sub(r"(?<=[a-z])o+(?=$|\d)", lambda x: "0" * len(x.group(0)), suffix)
                if norm_suffix != suffix:
                    tokens.append(f"{prefix}-{norm_suffix}")
    # 2. Alphanumeric words
    for w in re.findall(r"[a-z0-9][a-z0-9_\-\.]*", raw):
        if len(w) >= 2:
            tokens.append(w)
    # 3. Jieba search-mode Chinese words (filters stopwords)
    zh_only = re.sub(r"[^\u4e00-\u9fff]+", " ", raw)
    for seg in jieba.lcut_for_search(zh_only):
        seg = seg.strip()
        if seg and seg not in _STOPWORDS and len(seg) >= 2:
            tokens.append(seg)
    # 4. Chinese bigrams for fine-grained recall of compound technical terms
    zh_chars = re.findall(r"[\u4e00-\u9fff]", raw)
    for i in range(len(zh_chars) - 1):
        bg = zh_chars[i] + zh_chars[i + 1]
        if bg not in _STOPWORDS:
            tokens.append(bg)
    return tokens or re.findall(r"[\u4e00-\u9fff]|[a-z0-9]+", raw)


def _cosine_tf(q_tokens: list[str], d_tokens: list[str]) -> float:
    if not q_tokens or not d_tokens:
        return 0.0
    cq, cd = Counter(q_tokens), Counter(d_tokens)
    dot = sum(cq[t] * cd[t] for t in cq if t in cd)
    if dot == 0:
        return 0.0
    nq = math.sqrt(sum(v * v for v in cq.values()))
    nd = math.sqrt(sum(v * v for v in cd.values()))
    return round(dot / (nq * nd), 4)


def chunk_text(
    text: str,
    chunk_size: int = 240,
    overlap: int = 45,
    doc_title: str = "",
) -> list[dict[str, Any]]:
    """Backward-compatible wrapper returning structured Child Chunks."""
    _, children = build_parent_child_chunks(
        text,
        doc_title=doc_title,
        child_max_chars=chunk_size,
        child_overlap=overlap,
    )
    return children


def parse_document_bytes(filename: str, content: bytes) -> tuple[str, str]:
    """Backward-compatible wrapper returning (file_type, extracted_markdown)."""
    parsed = parse_document_structured(filename, content)
    return parsed.file_type, parsed.content_markdown


def summarize_long_text(text: str, max_chars: int = 180) -> str:
    clean = re.sub(r"[#|\-\*`]+", " ", text or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) <= max_chars:
        return clean
    sentences = re.split(r"(?<=[。！？；\.\!\?])", clean)
    summary = ""
    for s in sentences:
        if len(summary) + len(s) > max_chars:
            break
        summary += s
    return summary or (clean[:max_chars] + "...")


def prepare_document_index_fields(
    *,
    title: str,
    content_markdown: str,
    filename: str | None = None,
    raw_bytes: bytes | None = None,
    parser_engine: str = "native_markdown",
) -> dict[str, Any]:
    """Compute Parent Chunks, Child Chunks, summary, and content hash in one call."""
    parents, children = build_parent_child_chunks(content_markdown, doc_title=title)
    c_hash = compute_content_hash(raw_bytes if raw_bytes is not None else content_markdown)
    return {
        "content_text": content_markdown,
        "summary": summarize_long_text(content_markdown),
        "parent_chunks_json": parents,
        "chunks_json": children,
        "content_hash": c_hash,
        "parser_engine": parser_engine,
    }


def _parent_lookup(doc: AIKnowledgeBase) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for p in (doc.parent_chunks_json or []):
        pid = str(p.get("parent_id") or "")
        if pid:
            mapping[pid] = p
    return mapping


def _docs_fingerprint(visible_docs: list[AIKnowledgeBase]) -> tuple[tuple[str, str, int, str], ...]:
    """Deterministic fingerprint of visible corpus snapshot for lock-free cache validation."""
    items: list[tuple[str, str, int, str]] = []
    for d in visible_docs:
        h = str(getattr(d, "content_hash", None) or len(d.content_text or ""))
        c_len = len(d.chunks_json or [])
        st = str(getattr(d, "status", "active") or "active")
        items.append((str(d.id), h, c_len, st))
    items.sort(key=lambda x: x[0])
    return tuple(items)


class RAGKnowledgeEngine:
    """Enterprise RAG 2.5/V3 Engine: Cached BM25 + Parallel Milvus Dense + Adaptive Routing + Pruned Rerank."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache_version: int = 1
        self._bm25_cache: OrderedDict[tuple[Any, ...], _BM25Snapshot] = OrderedDict()
        self._query_cache: OrderedDict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = OrderedDict()
        self._stats: dict[str, int] = {
            "bm25_cache_hits": 0,
            "bm25_cache_misses": 0,
            "query_cache_hits": 0,
            "adaptive_fast_path_hits": 0,
            "slow_path_runs": 0,
        }

    def invalidate_cache(self) -> None:
        """Invalidate both BM25 snapshot cache and hot query TTL cache on any KB mutation."""
        with self._lock:
            self._cache_version += 1
            self._bm25_cache.clear()
            self._query_cache.clear()

    def cache_stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "cache_version": self._cache_version,
                "bm25_cached_snapshots": len(self._bm25_cache),
                "query_cached_entries": len(self._query_cache),
                **self._stats,
            }

    def _allowed(
        self,
        *,
        allowed_roles: list[str] | str | None,
        project_id: str | None,
        user: Optional[CurrentUserContext],
    ) -> bool:
        if not user or user.data_scope == DATA_SCOPE_PLATFORM:
            return True
        if isinstance(allowed_roles, str):
            role_tokens = [r.strip() for r in allowed_roles.split(",") if r.strip()]
        else:
            role_tokens = [str(r).strip() for r in (allowed_roles or []) if str(r).strip()]
        if role_tokens and user.role_code not in role_tokens:
            return False
        if project_id and user.project_id and project_id != user.project_id:
            return False
        return True

    async def sync_doc(self, doc: AIKnowledgeBase) -> bool:
        """Upsert an active document's child chunks into Milvus/Zilliz Cloud (deletes if archived)."""
        self.invalidate_cache()
        if not vector_store.is_enabled():
            return False
        try:
            if (getattr(doc, "status", "active") or "active") != "active":
                await vector_store.delete_doc(doc.id)
                return True
            await vector_store.upsert_doc(doc)
            return True
        except Exception as exc:
            logger.warning("RAG sync_doc failed for %s: %s", doc.doc_code, exc)
            return False

    async def delete_doc(self, doc_id: str) -> bool:
        self.invalidate_cache()
        if not vector_store.is_enabled():
            return False
        try:
            await vector_store.delete_doc(doc_id)
            return True
        except Exception as exc:
            logger.warning("RAG delete_doc failed for %s: %s", doc_id, exc)
            return False

    async def rebuild_index(self, db: AsyncSession) -> dict[str, Any]:
        self.invalidate_cache()
        if not vector_store.is_enabled():
            return {"ok": False, "reason": "vector_store_disabled", "docs": 0, "chunks": 0}
        docs = (await db.execute(select(AIKnowledgeBase))).scalars().all()
        active_docs = [d for d in docs if (getattr(d, "status", "active") or "active") == "active"]
        chunks = await vector_store.rebuild_all(active_docs)
        return {
            "ok": True,
            "collection": settings.MILVUS_COLLECTION,
            "embedding_model": settings.EMBEDDING_API_MODEL,
            "docs": len(active_docs),
            "skipped_archived": len(docs) - len(active_docs),
            "chunks": chunks,
        }

    async def vector_status(self) -> dict[str, Any]:
        info = await vector_store.status()
        info["rerank_enabled"] = reranker.is_enabled()
        info["rerank_model"] = getattr(settings, "RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
        info["rerank_top_n"] = int(getattr(settings, "RAG_RERANK_TOP_N", 8) or 8)
        info["rerank_max_chars"] = int(getattr(settings, "RAG_RERANK_MAX_CHARS", 1000) or 1000)
        info["adaptive_routing_enabled"] = bool(getattr(settings, "RAG_ADAPTIVE_ROUTING_ENABLED", True))
        info["mineru_mode"] = getattr(settings, "MINERU_MODE", "auto")
        info["mineru_cloud_configured"] = bool((getattr(settings, "MINERU_API_TOKEN", "") or "").strip())
        info["cache_stats"] = self.cache_stats()
        return info

    def _get_or_build_bm25_snapshot(
        self,
        visible_docs: list[AIKnowledgeBase],
        fingerprint: tuple[tuple[str, str, int, str], ...],
    ) -> Optional[_BM25Snapshot]:
        cache_key = (self._cache_version, fingerprint)
        with self._lock:
            snap = self._bm25_cache.get(cache_key)
            if snap is not None:
                self._bm25_cache.move_to_end(cache_key)
                self._stats["bm25_cache_hits"] += 1
                return snap

        # Build outside lock so concurrent queries don't stall on jieba tokenization
        entries: list[dict[str, Any]] = []
        tokenized_corpus: list[list[str]] = []
        for d in visible_docs:
            chunks = d.chunks_json or [{"chunk_id": "full", "parent_id": "", "text": d.content_text}]
            doc_status = getattr(d, "status", "active") or "active"
            doc_parser = getattr(d, "parser_engine", "native_markdown") or "native_markdown"
            for ch in chunks:
                ch_text = str(ch.get("text") or "").strip()
                if not ch_text:
                    continue
                sec_path = str(ch.get("section_path") or d.title)
                indexed_str = f"{d.title} {d.category} {sec_path} {ch_text}"
                toks = _tokenize_zh_en(indexed_str)
                if not toks:
                    continue
                entries.append(
                    {
                        "id": str(d.id),
                        "doc_code": str(d.doc_code),
                        "title": str(d.title),
                        "category": str(d.category),
                        "version": str(d.version),
                        "status": doc_status,
                        "parser_engine": doc_parser,
                        "chunk_id": str(ch.get("chunk_id") or "c-1"),
                        "parent_id": str(ch.get("parent_id") or ""),
                        "section_path": sec_path,
                        "chunk_type": str(ch.get("chunk_type") or "prose"),
                        "text": ch_text,
                        "summary": str(d.summary or ""),
                        "token_set": frozenset(toks),
                        "text_compact": re.sub(r"\s+", "", f"{d.title} {ch_text}").lower(),
                    }
                )
                tokenized_corpus.append(toks)

        if not entries:
            return None

        snap = _BM25Snapshot(
            bm25=BM25Okapi(tokenized_corpus),
            entries=entries,
            chunk_count=len(entries),
            built_at=time.monotonic(),
        )
        max_snaps = max(2, int(getattr(settings, "RAG_BM25_CACHE_MAX_SNAPSHOTS", 16) or 16))
        with self._lock:
            self._stats["bm25_cache_misses"] += 1
            self._bm25_cache[cache_key] = snap
            self._bm25_cache.move_to_end(cache_key)
            while len(self._bm25_cache) > max_snaps:
                self._bm25_cache.popitem(last=False)
        return snap

    def _bm25_recall(
        self,
        visible_docs: list[AIKnowledgeBase],
        query: str,
        limit: int = 24,
        fingerprint: Optional[tuple[tuple[str, str, int, str], ...]] = None,
    ) -> list[dict[str, Any]]:
        """Independent full-corpus BM25Okapi over all visible active child chunks (cached in memory)."""
        fp = fingerprint if fingerprint is not None else _docs_fingerprint(visible_docs)
        snap = self._get_or_build_bm25_snapshot(visible_docs, fp)
        if snap is None:
            return []

        q_tokens = _tokenize_zh_en(query)
        if not q_tokens:
            return []

        raw_scores = snap.bm25.get_scores(q_tokens)
        exact_codes = [re.sub(r"\s+", "", m.group(0)).lower() for m in _EXACT_CODE_RE.finditer(query)]
        q_set = set(q_tokens)

        scored: list[dict[str, Any]] = []
        for idx, entry in enumerate(snap.entries):
            base_bm25 = float(raw_scores[idx])
            overlap_cnt = len(q_set & entry["token_set"])
            coverage = overlap_cnt / max(1, len(q_set))

            # Exact technical code match bonus (e.g. DC-E104, CEM-BRM, SP-002, GB/T 18487.1)
            code_hits = sum(1 for c in exact_codes if c in entry["text_compact"]) if exact_codes else 0
            exact_bonus = 6.0 * code_hits if code_hits else 0.0

            final_bm25 = base_bm25 + exact_bonus
            if final_bm25 <= 0.0 and coverage <= 0.0:
                continue

            scored.append(
                {
                    "id": entry["id"],
                    "doc_code": entry["doc_code"],
                    "title": entry["title"],
                    "category": entry["category"],
                    "version": entry["version"],
                    "status": entry["status"],
                    "parser_engine": entry["parser_engine"],
                    "chunk_id": entry["chunk_id"],
                    "parent_id": entry["parent_id"],
                    "section_path": entry["section_path"],
                    "chunk_type": entry["chunk_type"],
                    "text": entry["text"],
                    "summary": entry["summary"],
                    "bm25_score": round(final_bm25, 4),
                    "lexical_coverage": round(coverage, 4),
                    "exact_code_hits": code_hits,
                }
            )

        scored.sort(key=lambda x: (x["exact_code_hits"], x["bm25_score"]), reverse=True)
        return scored[:limit]

    @staticmethod
    def _extract_fast_path_codes(query: str) -> list[str]:
        """Return unique fault/spare-part/protocol codes if query qualifies for single-hop Fast Path."""
        q = (query or "").strip()
        if not q or len(q) > 42:
            return []
        unique_codes = list(dict.fromkeys(m.group(0).lower() for m in _UNIQUE_CODE_RE.finditer(q)))
        if not unique_codes:
            return []
        if _MULTI_HOP_CONNECTOR_RE.search(q):
            return []
        # If query references a fault/protocol code AND also asks for spare parts/LOTO/pricing, it's cross-doc multi-hop
        has_non_spare_code = any(not c.startswith("sp-") for c in unique_codes)
        if has_non_spare_code and _CROSS_DOC_FROM_FAULT_RE.search(q):
            return []
        return unique_codes

    @staticmethod
    def _diversify_top_k(candidates: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
        """Pass 1 picks the best parent chunk per distinct doc; Pass 2 backfills if distinct docs < top_k."""
        diversified: list[dict[str, Any]] = []
        overflow: list[dict[str, Any]] = []
        seen_docs: set[str] = set()
        for c in candidates:
            if c["id"] not in seen_docs:
                seen_docs.add(c["id"])
                diversified.append(c)
            else:
                overflow.append(c)
        return (diversified + overflow)[:top_k]

    @staticmethod
    def _hydrate_parents(
        candidates: list[dict[str, Any]],
        parent_maps: dict[str, dict[str, dict[str, Any]]],
    ) -> None:
        for item in candidates:
            pid = item["parent_id"]
            p_obj = parent_maps.get(item["id"], {}).get(pid) if pid else None
            if p_obj and str(p_obj.get("text") or "").strip():
                item["parent_text"] = str(p_obj["text"])
                item["section_path"] = str(p_obj.get("section_path") or item["section_path"])
                item["chunk_type"] = str(p_obj.get("chunk_type") or item["chunk_type"])
            else:
                item["parent_text"] = item["matched_child"]

    def _get_query_cache(self, cache_key: tuple[Any, ...]) -> Optional[list[dict[str, Any]]]:
        ttl = int(getattr(settings, "RAG_QUERY_CACHE_TTL_SECONDS", 120) or 0)
        if ttl <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._query_cache.get(cache_key)
            if entry is None:
                return None
            ts, payload = entry
            if now - ts > ttl:
                self._query_cache.pop(cache_key, None)
                return None
            self._query_cache.move_to_end(cache_key)
            self._stats["query_cache_hits"] += 1
            return [dict(r) for r in payload]

    def _set_query_cache(self, cache_key: tuple[Any, ...], results: list[dict[str, Any]]) -> None:
        ttl = int(getattr(settings, "RAG_QUERY_CACHE_TTL_SECONDS", 120) or 0)
        if ttl <= 0:
            return
        with self._lock:
            self._query_cache[cache_key] = (time.monotonic(), [dict(r) for r in results])
            self._query_cache.move_to_end(cache_key)
            while len(self._query_cache) > 256:
                self._query_cache.popitem(last=False)

    async def search(
        self,
        db: AsyncSession,
        *,
        query: str,
        user: Optional[CurrentUserContext] = None,
        category: Optional[str] = None,
        top_k: int = 4,
        include_archived: bool = False,
        use_rerank: bool = True,
        adaptive_routing: bool = True,
        use_cache: bool = True,
        min_bm25_only: float = 1.6,
        min_vector_only: float = 0.44,
    ) -> list[dict[str, Any]]:
        """Dual-path Hybrid Retrieval with BM25 Cache, Async Concurrency, Adaptive Routing & Pruned Rerank."""
        stmt = select(AIKnowledgeBase)
        if category:
            stmt = stmt.where(AIKnowledgeBase.category == category)
        docs = (await db.execute(stmt)).scalars().all()

        visible_docs: list[AIKnowledgeBase] = []
        for d in docs:
            doc_status = getattr(d, "status", "active") or "active"
            if not include_archived and doc_status != "active":
                continue
            if not self._allowed(allowed_roles=d.allowed_roles, project_id=d.project_id, user=user):
                continue
            visible_docs.append(d)

        if not visible_docs:
            return []

        fp = _docs_fingerprint(visible_docs)
        eff_adaptive = bool(adaptive_routing and getattr(settings, "RAG_ADAPTIVE_ROUTING_ENABLED", True))
        q_cache_key = (
            self._cache_version,
            fp,
            (query or "").strip().lower(),
            category or "",
            top_k,
            include_archived,
            use_rerank,
            eff_adaptive,
            vector_store.is_enabled(),
        )
        if use_cache:
            cached = self._get_query_cache(q_cache_key)
            if cached is not None:
                return cached

        doc_map: dict[str, AIKnowledgeBase] = {d.id: d for d in visible_docs}
        parent_maps: dict[str, dict[str, dict[str, Any]]] = {d.id: _parent_lookup(d) for d in visible_docs}
        recall_limit = max(top_k * 5, 24)
        rrf_k = int(getattr(settings, "RAG_RRF_K", 60) or 60)
        w_vec = float(settings.RAG_VECTOR_WEIGHT)
        w_lex = float(settings.RAG_LEXICAL_WEIGHT)

        # ------------------------------------------------------------------
        # Adaptive Fast Path: unambiguous single-hop exact code lookup (<10ms)
        # ------------------------------------------------------------------
        precomputed_bm25: Optional[list[dict[str, Any]]] = None
        fast_codes = self._extract_fast_path_codes(query) if eff_adaptive else []
        if fast_codes:
            precomputed_bm25 = await asyncio.to_thread(
                self._bm25_recall, visible_docs, query, recall_limit, fp
            )
            if (
                precomputed_bm25
                and precomputed_bm25[0]["exact_code_hits"] >= len(fast_codes)
                and precomputed_bm25[0]["bm25_score"] >= 8.0
            ):
                with self._lock:
                    self._stats["adaptive_fast_path_hits"] += 1

                # Keep only high-confidence exact/lexical matches and back-fetch parent chunks directly
                best_by_parent: dict[tuple[str, str], dict[str, Any]] = {}
                for rank, h in enumerate(precomputed_bm25, start=1):
                    if h["exact_code_hits"] <= 0 and not (h["bm25_score"] >= min_bm25_only and h["lexical_coverage"] >= 0.14):
                        continue
                    pkey = (h["id"], h["parent_id"] or h["chunk_id"])
                    code_mult = 2.2 if h["exact_code_hits"] > 0 else 1.0
                    rrf_val = (w_lex * code_mult) / (rrf_k + rank)
                    item = {
                        "id": h["id"],
                        "doc_code": h["doc_code"],
                        "title": h["title"],
                        "category": h["category"],
                        "version": h["version"],
                        "status": h["status"],
                        "parser_engine": h["parser_engine"],
                        "chunk_id": h["chunk_id"],
                        "parent_id": h["parent_id"],
                        "section_path": h["section_path"],
                        "chunk_type": h["chunk_type"],
                        "matched_child": h["text"],
                        "summary": h["summary"],
                        "vector_score": None,
                        "bm25_score": h["bm25_score"],
                        "lexical_coverage": h["lexical_coverage"],
                        "exact_code_hits": h["exact_code_hits"],
                        "rrf_score": rrf_val,
                        "rerank_score": None,
                    }
                    prev = best_by_parent.get(pkey)
                    if prev is None or (item["exact_code_hits"], item["bm25_score"]) > (
                        prev["exact_code_hits"],
                        prev["bm25_score"],
                    ):
                        best_by_parent[pkey] = item

                fast_cands = sorted(
                    best_by_parent.values(),
                    key=lambda x: (x["exact_code_hits"], x["bm25_score"]),
                    reverse=True,
                )
                selected = self._diversify_top_k(fast_cands, top_k)
                self._hydrate_parents(selected, parent_maps)

                results: list[dict[str, Any]] = []
                for c in selected:
                    final_score = round(min(0.99, 1.0 - math.exp(-0.22 * float(c["bm25_score"]))), 4)
                    results.append(
                        {
                            "id": c["id"],
                            "doc_code": c["doc_code"],
                            "title": c["title"],
                            "category": c["category"],
                            "version": c["version"],
                            "status": c["status"],
                            "parser_engine": c["parser_engine"],
                            "score": final_score,
                            "vector_score": None,
                            "bm25_score": c["bm25_score"],
                            "lexical_score": c["bm25_score"],
                            "rrf_score": round(float(c["rrf_score"]), 5),
                            "rerank_score": None,
                            "retrieval_mode": "adaptive_fast_exact_code",
                            "routing_path": "fast_exact_code",
                            "chunk_id": c["chunk_id"],
                            "parent_id": c["parent_id"],
                            "section_path": c["section_path"],
                            "chunk_type": c["chunk_type"],
                            "matched_child": c["matched_child"][:360],
                            "snippet": c["parent_text"][:1200],
                            "summary": c["summary"],
                        }
                    )
                if use_cache:
                    self._set_query_cache(q_cache_key, results)
                return results

        # ------------------------------------------------------------------
        # Slow Path: True Async Concurrent Dual-Path Recall via asyncio.gather
        # ------------------------------------------------------------------
        with self._lock:
            self._stats["slow_path_runs"] += 1

        vec_hits: list[dict[str, Any]] = []
        vec_used = False
        vec_failed = False

        async def _run_vec() -> list[dict[str, Any]]:
            return await vector_store.search(
                query,
                limit=recall_limit,
                category=category,
                user=user,
                include_archived=include_archived,
            )

        if precomputed_bm25 is not None:
            bm25_hits = precomputed_bm25
            if vector_store.is_enabled():
                try:
                    raw_vec = await _run_vec()
                    vec_hits = [h for h in raw_vec if h["id"] in doc_map]
                    vec_used = bool(vec_hits)
                except Exception as exc:
                    vec_failed = True
                    logger.warning("RAG Milvus dense recall failed, continuing with BM25 path: %s", exc)
        elif vector_store.is_enabled():
            bm25_res, vec_res = await asyncio.gather(
                asyncio.to_thread(self._bm25_recall, visible_docs, query, recall_limit, fp),
                _run_vec(),
                return_exceptions=True,
            )
            if isinstance(bm25_res, Exception):
                logger.warning("RAG BM25 recall exception: %s", bm25_res)
                bm25_hits = []
            else:
                bm25_hits = bm25_res

            if isinstance(vec_res, Exception):
                vec_failed = True
                logger.warning("RAG Milvus dense recall failed, continuing with BM25 path: %s", vec_res)
            else:
                vec_hits = [h for h in vec_res if h["id"] in doc_map]
                vec_used = bool(vec_hits)
        else:
            bm25_hits = await asyncio.to_thread(self._bm25_recall, visible_docs, query, recall_limit, fp)

        # RRF Fusion across (doc_id, chunk_id)
        fused: dict[tuple[str, str], dict[str, Any]] = {}

        for rank, h in enumerate(vec_hits, start=1):
            key = (h["id"], h["chunk_id"])
            doc = doc_map[h["id"]]
            entry = fused.setdefault(
                key,
                {
                    "id": doc.id,
                    "doc_code": doc.doc_code,
                    "title": doc.title,
                    "category": doc.category,
                    "version": doc.version,
                    "status": getattr(doc, "status", "active") or "active",
                    "parser_engine": getattr(doc, "parser_engine", "native_markdown") or "native_markdown",
                    "chunk_id": h["chunk_id"],
                    "parent_id": h.get("parent_id") or "",
                    "section_path": h.get("section_path") or doc.title,
                    "chunk_type": h.get("chunk_type") or "prose",
                    "matched_child": h["text"],
                    "summary": doc.summary,
                    "vector_score": None,
                    "bm25_score": 0.0,
                    "lexical_coverage": 0.0,
                    "exact_code_hits": 0,
                    "rrf_score": 0.0,
                    "rerank_score": None,
                },
            )
            entry["vector_score"] = h["vector_score"]
            entry["rrf_score"] += w_vec / (rrf_k + rank)

        for rank, h in enumerate(bm25_hits, start=1):
            key = (h["id"], h["chunk_id"])
            entry = fused.setdefault(
                key,
                {
                    "id": h["id"],
                    "doc_code": h["doc_code"],
                    "title": h["title"],
                    "category": h["category"],
                    "version": h["version"],
                    "status": h["status"],
                    "parser_engine": h["parser_engine"],
                    "chunk_id": h["chunk_id"],
                    "parent_id": h["parent_id"],
                    "section_path": h["section_path"],
                    "chunk_type": h["chunk_type"],
                    "matched_child": h["text"],
                    "summary": h["summary"],
                    "vector_score": None,
                    "bm25_score": 0.0,
                    "lexical_coverage": 0.0,
                    "exact_code_hits": 0,
                    "rrf_score": 0.0,
                    "rerank_score": None,
                },
            )
            entry["bm25_score"] = h["bm25_score"]
            entry["lexical_coverage"] = h["lexical_coverage"]
            entry["exact_code_hits"] = h["exact_code_hits"]
            # Give exact technical code hits strong RRF priority
            code_mult = 2.2 if h["exact_code_hits"] > 0 else 1.0
            entry["rrf_score"] += (w_lex * code_mult) / (rrf_k + rank)

        if not fused:
            if use_cache:
                self._set_query_cache(q_cache_key, [])
            return []

        # Out-of-domain refusal filter before parent dedup & rerank
        filtered: list[dict[str, Any]] = []
        for item in fused.values():
            v_score = item["vector_score"]
            b_score = item["bm25_score"]
            cov = item["lexical_coverage"]
            code_hits = item["exact_code_hits"]
            if code_hits > 0:
                filtered.append(item)
            elif v_score is not None and v_score >= min_vector_only:
                filtered.append(item)
            elif b_score >= min_bm25_only and cov >= 0.14:
                filtered.append(item)

        if not filtered:
            if use_cache:
                self._set_query_cache(q_cache_key, [])
            return []

        # Deduplicate by (doc_id, parent_id or chunk_id), keeping best-scoring child per parent
        best_by_parent: dict[tuple[str, str], dict[str, Any]] = {}
        for item in filtered:
            pkey = (item["id"], item["parent_id"] or item["chunk_id"])
            prev = best_by_parent.get(pkey)
            if prev is None or (item["exact_code_hits"], item["rrf_score"], item["bm25_score"]) > (
                prev["exact_code_hits"],
                prev["rrf_score"],
                prev["bm25_score"],
            ):
                best_by_parent[pkey] = item

        # Pruned Rerank candidate pool (default Top-8 instead of Top-12)
        rerank_top_n = max(top_k, int(getattr(settings, "RAG_RERANK_TOP_N", 8) or 8))
        rerank_max_chars = max(400, int(getattr(settings, "RAG_RERANK_MAX_CHARS", 1000) or 1000))
        candidates = sorted(
            best_by_parent.values(),
            key=lambda x: (x["exact_code_hits"], x["rrf_score"], x["vector_score"] or 0.0, x["bm25_score"]),
            reverse=True,
        )[: max(top_k * 2, rerank_top_n)]

        # Back-fetch complete Parent Chunk text for each candidate
        self._hydrate_parents(candidates, parent_maps)

        # Optional Cross-Encoder Rerank on pruned Parent candidates
        rerank_used = False
        rerank_min = float(getattr(settings, "RAG_RERANK_MIN_SCORE", 0.15) or 0.15)
        if use_rerank and reranker.is_enabled() and len(candidates) > 1:
            rerank_texts = [c["parent_text"][:rerank_max_chars] for c in candidates]
            rr_scores = await reranker.rerank(query, rerank_texts, top_n=len(candidates))
            if rr_scores:
                rerank_used = True
                score_by_idx = {idx: sc for idx, sc in rr_scores}
                for idx, c in enumerate(candidates):
                    c["rerank_score"] = score_by_idx.get(idx, 0.0)
                # Calibrated Cross-Encoder refusal gate (blocks Near-OOD traps like Tesla NACS scoring ~0.08)
                candidates = [
                    c for c in candidates if (c["rerank_score"] or 0.0) >= rerank_min or c["exact_code_hits"] > 0
                ]
                candidates.sort(
                    key=lambda x: (x["rerank_score"] or 0.0, x["exact_code_hits"], x["rrf_score"]),
                    reverse=True,
                )

        if not candidates:
            if use_cache:
                self._set_query_cache(q_cache_key, [])
            return []

        selected = self._diversify_top_k(candidates, top_k)

        # Build mode & routing labels
        if vec_used and rerank_used:
            mode = "hybrid_bm25_milvus_rrf_rerank"
            routing_path = "slow_hybrid_rerank"
        elif vec_used:
            mode = "hybrid_bm25_milvus_rrf"
            routing_path = "slow_hybrid_rrf"
        elif rerank_used:
            mode = "bm25_rerank_fallback" if vec_failed else "bm25_rerank"
            routing_path = "slow_bm25_rerank"
        else:
            mode = "bm25_parent_fallback" if vec_failed else "bm25_parent"
            routing_path = "slow_bm25_only"

        # Normalize final display score to 0..1 for UI & callers
        max_rrf = max(c["rrf_score"] for c in selected) or 1.0
        results = []
        for c in selected:
            if c["rerank_score"] is not None:
                final_score = round(float(c["rerank_score"]), 4)
            elif c["vector_score"] is not None:
                final_score = round(min(1.0, 0.65 * float(c["vector_score"]) + 0.35 * (c["rrf_score"] / max_rrf)), 4)
            else:
                final_score = round(min(0.99, 1.0 - math.exp(-0.22 * float(c["bm25_score"]))), 4)

            results.append(
                {
                    "id": c["id"],
                    "doc_code": c["doc_code"],
                    "title": c["title"],
                    "category": c["category"],
                    "version": c["version"],
                    "status": c["status"],
                    "parser_engine": c["parser_engine"],
                    "score": final_score,
                    "vector_score": c["vector_score"],
                    "bm25_score": c["bm25_score"],
                    "lexical_score": c["bm25_score"],
                    "rrf_score": round(float(c["rrf_score"]), 5),
                    "rerank_score": c["rerank_score"],
                    "retrieval_mode": mode,
                    "routing_path": routing_path,
                    "chunk_id": c["chunk_id"],
                    "parent_id": c["parent_id"],
                    "section_path": c["section_path"],
                    "chunk_type": c["chunk_type"],
                    "matched_child": c["matched_child"][:360],
                    "snippet": c["parent_text"][:1200],
                    "summary": c["summary"],
                }
            )
        if use_cache:
            self._set_query_cache(q_cache_key, results)
        return results


rag_engine = RAGKnowledgeEngine()
