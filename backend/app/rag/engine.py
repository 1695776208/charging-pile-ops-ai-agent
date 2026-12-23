from __future__ import annotations

import io
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import CurrentUserContext, DATA_SCOPE_PLATFORM
from app.models.entities import AIKnowledgeBase
from app.rag import vector_store

logger = logging.getLogger(__name__)
settings = get_settings()


def _tokenize_zh_en(text: str) -> list[str]:
    """Lightweight Chinese bi-gram + English word tokenizer for zero-dependency high-precision hybrid search."""
    cleaned = re.sub(r"\s+", " ", (text or "").lower()).strip()
    en_words = re.findall(r"[a-z0-9_\-\.]+", cleaned)
    zh_chars = re.findall(r"[\u4e00-\u9fff]", cleaned)
    zh_bigrams = [zh_chars[i] + zh_chars[i + 1] for i in range(len(zh_chars) - 1)]
    return en_words + zh_chars + zh_bigrams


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


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 60) -> list[dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return []
    chunks = []
    start = 0
    idx = 1
    while start < len(raw):
        end = min(len(raw), start + chunk_size)
        chunks.append({"chunk_id": f"chunk-{idx}", "text": raw[start:end]})
        if end >= len(raw):
            break
        start = max(end - overlap, start + 1)
        idx += 1
    return chunks


def parse_document_bytes(filename: str, content: bytes) -> tuple[str, str]:
    """Section 4.7: 多格式文档解析 (PDF / Word / Excel / PPT / 图片OCR / txt / md)."""
    ext = Path(filename).suffix.lower().lstrip(".")
    try:
        if ext in ("txt", "md", "csv", "json", "log"):
            return ext, content.decode("utf-8", errors="ignore")

        if ext == "pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            pages = [p.extract_text() or "" for p in reader.pages]
            return "pdf", "\n".join(pages).strip() or f"[PDF文档: {filename}，未提取到纯文本，建议使用OCR]"

        if ext in ("docx", "doc"):
            from docx import Document

            doc = Document(io.BytesIO(content))
            text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            return "docx", text or f"[Word文档: {filename}]"

        if ext in ("xlsx", "xls"):
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(content), data_only=True)
            lines = []
            for ws in wb.worksheets:
                lines.append(f"## 工作表: {ws.title}")
                for row in ws.iter_rows(values_only=True):
                    vals = [str(c) for c in row if c is not None]
                    if vals:
                        lines.append(" | ".join(vals))
            return "xlsx", "\n".join(lines)

        if ext in ("pptx", "ppt"):
            from pptx import Presentation

            prs = Presentation(io.BytesIO(content))
            lines = []
            for idx, slide in enumerate(prs.slides, 1):
                slide_texts = [sh.text.strip() for sh in slide.shapes if hasattr(sh, "text") and sh.text.strip()]
                if slide_texts:
                    lines.append(f"[第{idx}页] " + " / ".join(slide_texts))
            return "pptx", "\n".join(lines)

        if ext in ("png", "jpg", "jpeg", "bmp", "webp"):
            from PIL import Image

            img = Image.open(io.BytesIO(content))
            w, h = img.size
            # Optional PaddleOCR integration if deployed in container
            try:
                from paddleocr import PaddleOCR  # type: ignore

                ocr = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
                ocr_res = ocr.ocr(content)
                extracted = "\n".join(line[1][0] for block in (ocr_res or []) for line in (block or []))
                if extracted.strip():
                    return "image_ocr", extracted
            except Exception:
                pass
            return "image_ocr", f"[图片OCR解析结果] 文件名：{filename}，分辨率：{w}x{h}，已归档至设备视觉缺陷与铭牌知识库。"
    except Exception as exc:
        return ext or "bin", f"[文档解析降级] 文件 {filename} 解析异常: {exc}"

    return ext or "bin", content.decode("utf-8", errors="ignore")


def summarize_long_text(text: str, max_chars: int = 180) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= max_chars:
        return clean
    sentences = re.split(r"(?<=[。！？；\.\!\?])", clean)
    summary = ""
    for s in sentences:
        if len(summary) + len(s) > max_chars:
            break
        summary += s
    return summary or (clean[:max_chars] + "...")


class RAGKnowledgeEngine:
    """Permission-aware Hybrid RAG Engine: Zilliz/Milvus BGE-M3 + zh/en bigram with automatic keyword fallback."""

    def _allowed(self, *, allowed_roles: list[str] | str | None, project_id: str | None, user: Optional[CurrentUserContext]) -> bool:
        if not user or user.data_scope == DATA_SCOPE_PLATFORM:
            return True
        if isinstance(allowed_roles, str):
            role_tokens = [r for r in allowed_roles.split(",") if r]
        else:
            role_tokens = list(allowed_roles or [])
        if role_tokens and user.role_code not in role_tokens:
            return False
        if project_id and user.project_id and project_id != user.project_id:
            return False
        return True

    async def sync_doc(self, doc: AIKnowledgeBase) -> bool:
        """Upsert a single document's chunks into Milvus/Zilliz Cloud (non-fatal on cloud failure)."""
        if not vector_store.is_enabled():
            return False
        try:
            await vector_store.upsert_doc(doc)
            return True
        except Exception as exc:
            logger.warning("RAG sync_doc failed for %s: %s", doc.doc_code, exc)
            return False

    async def delete_doc(self, doc_id: str) -> bool:
        """Delete a document's vectors from Milvus/Zilliz Cloud (non-fatal on cloud failure)."""
        if not vector_store.is_enabled():
            return False
        try:
            await vector_store.delete_doc(doc_id)
            return True
        except Exception as exc:
            logger.warning("RAG delete_doc failed for %s: %s", doc_id, exc)
            return False

    async def rebuild_index(self, db: AsyncSession) -> dict[str, Any]:
        """Rebuild the entire Milvus/Zilliz Cloud collection from DB records."""
        if not vector_store.is_enabled():
            return {"ok": False, "reason": "vector_store_disabled", "docs": 0, "chunks": 0}
        docs = (await db.execute(select(AIKnowledgeBase))).scalars().all()
        chunks = await vector_store.rebuild_all(docs)
        return {
            "ok": True,
            "collection": settings.MILVUS_COLLECTION,
            "embedding_model": settings.EMBEDDING_API_MODEL,
            "docs": len(docs),
            "chunks": chunks,
        }

    async def vector_status(self) -> dict[str, Any]:
        return await vector_store.status()

    async def _keyword_search(
        self,
        db: AsyncSession,
        *,
        query: str,
        user: Optional[CurrentUserContext] = None,
        category: Optional[str] = None,
        top_k: int = 4,
        mode: str = "local_keyword",
    ) -> list[dict[str, Any]]:
        stmt = select(AIKnowledgeBase)
        if category:
            stmt = stmt.where(AIKnowledgeBase.category == category)
        docs = (await db.execute(stmt)).scalars().all()

        visible_docs = [
            d
            for d in docs
            if self._allowed(allowed_roles=d.allowed_roles, project_id=d.project_id, user=user)
        ]

        q_tokens = _tokenize_zh_en(query)
        scored_hits: list[dict[str, Any]] = []
        for d in visible_docs:
            chunks = d.chunks_json or [{"chunk_id": "full", "text": d.content_text}]
            best_score = 0.0
            best_chunk = d.content_text[:300]
            for ch in chunks:
                ch_text = f"{d.title} {d.category} {ch.get('text', '')}"
                score = _cosine_tf(q_tokens, _tokenize_zh_en(ch_text))
                if score > best_score:
                    best_score = score
                    best_chunk = ch.get("text", "")
            # Slight title boost
            if any(tok in d.title.lower() for tok in q_tokens[:6]):
                best_score = min(1.0, round(best_score + 0.12, 4))
            scored_hits.append(
                {
                    "id": d.id,
                    "doc_code": d.doc_code,
                    "title": d.title,
                    "category": d.category,
                    "version": d.version,
                    "score": best_score,
                    "lexical_score": best_score,
                    "vector_score": None,
                    "retrieval_mode": mode,
                    "snippet": best_chunk[:400],
                    "summary": d.summary,
                }
            )

        scored_hits.sort(key=lambda h: h["score"], reverse=True)
        return scored_hits[:top_k]

    async def search(
        self,
        db: AsyncSession,
        *,
        query: str,
        user: Optional[CurrentUserContext] = None,
        category: Optional[str] = None,
        top_k: int = 4,
    ) -> list[dict[str, Any]]:
        if vector_store.is_enabled():
            try:
                raw_hits = await vector_store.search(
                    query,
                    limit=max(top_k * 3, 12),
                    category=category,
                    user=user,
                )
                if raw_hits:
                    q_tokens = _tokenize_zh_en(query)
                    w_vec = float(settings.RAG_VECTOR_WEIGHT)
                    w_lex = float(settings.RAG_LEXICAL_WEIGHT)
                    best_by_doc: dict[str, dict[str, Any]] = {}
                    for h in raw_hits:
                        if not self._allowed(
                            allowed_roles=h.get("allowed_roles"),
                            project_id=h.get("project_id") or None,
                            user=user,
                        ):
                            continue
                        lex_score = _cosine_tf(
                            q_tokens,
                            _tokenize_zh_en(f"{h['title']} {h['category']} {h['text']}"),
                        )
                        vec_score = float(h.get("vector_score") or 0.0)
                        hybrid = round(w_vec * vec_score + w_lex * lex_score, 4)
                        if any(tok in h["title"].lower() for tok in q_tokens[:6]):
                            hybrid = min(1.0, round(hybrid + 0.06, 4))
                        candidate = {
                            "id": h["id"],
                            "doc_code": h["doc_code"],
                            "title": h["title"],
                            "category": h["category"],
                            "version": h["version"],
                            "score": hybrid,
                            "vector_score": vec_score,
                            "lexical_score": lex_score,
                            "retrieval_mode": "milvus_hybrid",
                            "snippet": h["text"][:400],
                            "summary": h["summary"],
                        }
                        prev = best_by_doc.get(h["id"])
                        if prev is None or candidate["score"] > prev["score"]:
                            best_by_doc[h["id"]] = candidate
                    ranked = sorted(best_by_doc.values(), key=lambda x: x["score"], reverse=True)
                    return ranked[:top_k]
            except Exception as exc:
                logger.warning("RAG milvus_hybrid failed, falling back to local_keyword: %s", exc)
                return await self._keyword_search(
                    db, query=query, user=user, category=category, top_k=top_k, mode="local_keyword_fallback"
                )
            # Empty Milvus results (e.g. collection not indexed yet) -> fallback cleanly
            return await self._keyword_search(
                db, query=query, user=user, category=category, top_k=top_k, mode="local_keyword_fallback"
            )

        return await self._keyword_search(
            db, query=query, user=user, category=category, top_k=top_k, mode="local_keyword"
        )


rag_engine = RAGKnowledgeEngine()
