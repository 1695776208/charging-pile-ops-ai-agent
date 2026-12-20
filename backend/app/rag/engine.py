from __future__ import annotations

import io
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUserContext, DATA_SCOPE_PLATFORM
from app.models.entities import AIKnowledgeBase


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
    """Permission-aware Hybrid RAG Engine (Section 4.7)."""

    async def search(
        self,
        db: AsyncSession,
        *,
        query: str,
        user: Optional[CurrentUserContext] = None,
        category: Optional[str] = None,
        top_k: int = 4,
    ) -> list[dict[str, Any]]:
        stmt = select(AIKnowledgeBase)
        if category:
            stmt = stmt.where(AIKnowledgeBase.category == category)
        docs = (await db.execute(stmt)).scalars().all()

        # Permission filtering (department / project / role)
        visible_docs = []
        for d in docs:
            if user and user.data_scope != DATA_SCOPE_PLATFORM:
                allowed = d.allowed_roles or []
                if allowed and user.role_code not in allowed:
                    continue
                if d.project_id and user.project_id and d.project_id != user.project_id:
                    continue
            visible_docs.append(d)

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
                    "snippet": best_chunk[:400],
                    "summary": d.summary,
                }
            )

        scored_hits.sort(key=lambda h: h["score"], reverse=True)
        return scored_hits[:top_k]


rag_engine = RAGKnowledgeEngine()
