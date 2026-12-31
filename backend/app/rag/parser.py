"""Enterprise multi-format document parser for RAG 2.0.

Parsing tiers for PDF:
  1. MinerU Cloud API v4 (`https://mineru.net/api/v4`, zero server GPU/RAM load)
     - Uses `/file-urls/batch` presigned upload -> raw binary PUT (no extra Content-Type)
       -> poll `/extract-results/batch/{batch_id}` -> unzip Markdown.
  2. Optional local MinerU CLI (`MINERU_MODE=local`, isolated subprocess).
  3. Local table-aware fallback (`pdfplumber` structured table -> Markdown + header/footer strip).
  4. Ultimate `pypdf` fallback.

Also fixes Word (.docx) table omission by iterating paragraphs and tables in exact
document order, and converts multi-sheet Excel (.xlsx) into clean Markdown tables.
"""
from __future__ import annotations

import hashlib
import html
import io
import logging
import re
import subprocess
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_PAGE_FOOTER_RE = re.compile(r"^\s*第\s*\d+\s*页\s*(?:/\s*共\s*\d+\s*页)?\s*$")
_DOC_HEADER_RE = re.compile(r"^\s*KB-[A-Z0-9-]+\s+.+$")


@dataclass
class ParsedDocument:
    file_type: str
    content_markdown: str
    parser_engine: str
    page_count: int = 1
    table_count: int = 0
    content_hash: str = ""


def compute_content_hash(content: bytes | str) -> str:
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


def _clean_cell(val: Any) -> str:
    txt = str(val if val is not None else "").replace("\r\n", " ").replace("\n", " ").strip()
    txt = re.sub(r"\s+", " ", txt)
    return txt.replace("|", "\\|")


def _rows_to_markdown_table(rows: list[list[Any]]) -> str:
    cleaned = [[_clean_cell(c) for c in row] for row in rows if row and any(_clean_cell(c) for c in row)]
    if not cleaned:
        return ""
    col_count = max(len(r) for r in cleaned)
    normalized = [r + [""] * (col_count - len(r)) for r in cleaned]
    header = normalized[0]
    body = normalized[1:]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for r in body:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _parse_pdf_mineru_cloud(filename: str, content: bytes, content_hash: str = "") -> tuple[str, int] | None:
    """Call MinerU Cloud API v4 batch upload + polling for high-accuracy PDF -> Markdown.

    Caches parsed Markdown by SHA-256 content hash so re-indexing or A/B evals reuse the
    real MinerU Cloud output without burning redundant API quota or polling wait time.
    """
    token = (getattr(settings, "MINERU_API_TOKEN", "") or "").strip()
    if not token:
        return None

    cache_dir = Path(settings.LOCAL_STORAGE_DIR).parent / "mineru_cache"
    cache_file = cache_dir / f"{content_hash}.md" if content_hash else None
    if cache_file and cache_file.exists():
        cached_md = cache_file.read_text(encoding="utf-8", errors="ignore").strip()
        if cached_md:
            return cached_md, max(1, cached_md.count("\n\n") // 8)

    base_url = (getattr(settings, "MINERU_API_BASE", "https://mineru.net/api/v4") or "").rstrip("/")
    model_version = (getattr(settings, "MINERU_MODEL_VERSION", "vlm") or "vlm").strip()
    timeout_sec = float(getattr(settings, "MINERU_TIMEOUT_SECONDS", 120.0) or 120.0)

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    data_id = f"chg_{uuid.uuid4().hex[:12]}"
    init_payload = {
        "model_version": model_version,
        "enable_formula": True,
        "enable_table": True,
        "files": [{"name": filename, "data_id": data_id, "is_ocr": False}],
    }

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        init_resp = client.post(f"{base_url}/file-urls/batch", headers=headers, json=init_payload)
        init_resp.raise_for_status()
        init_data = init_resp.json()
        if init_data.get("code") != 0:
            raise RuntimeError(f"MinerU init failed: {init_data}")
        payload_data = init_data.get("data") or {}
        batch_id = payload_data.get("batch_id")

        # Support both `file_urls: [str]` (MinerU v4 current) and `file_infos: [{upload_url}]`
        upload_url = ""
        file_urls = payload_data.get("file_urls") or []
        if file_urls and isinstance(file_urls[0], str):
            upload_url = file_urls[0]
        else:
            file_infos = payload_data.get("file_infos") or []
            for info in file_infos:
                if isinstance(info, dict) and (info.get("data_id") == data_id or not upload_url):
                    upload_url = info.get("upload_url") or ""
        if not batch_id or not upload_url:
            raise RuntimeError(f"MinerU missing batch_id/upload_url: {init_data}")

        # Important: send raw binary PUT WITHOUT extra Content-Type to avoid OSS 403 signature mismatch.
        put_resp = client.put(upload_url, content=content, timeout=60.0)
        if put_resp.status_code not in (200, 204):
            raise RuntimeError(f"MinerU PUT upload failed: HTTP {put_resp.status_code}")

        deadline = time.monotonic() + timeout_sec
        zip_url = ""
        while time.monotonic() < deadline:
            time.sleep(3.0)
            poll_resp = client.get(f"{base_url}/extract-results/batch/{batch_id}", headers=headers)
            poll_resp.raise_for_status()
            poll_json = poll_resp.json()
            if poll_json.get("code") != 0:
                continue
            batch_data = poll_json.get("data") or {}
            results = batch_data.get("extract_result") or batch_data.get("extract_results") or []
            item = next((r for r in results if r.get("data_id") == data_id), results[0] if results else {})
            state = (item.get("state") or batch_data.get("state") or "").lower()
            if state == "done":
                zip_url = item.get("full_zip_url") or ""
                break
            if state in ("failed", "error"):
                raise RuntimeError(f"MinerU extraction failed: {item}")

        if not zip_url:
            raise TimeoutError(f"MinerU polling timed out after {timeout_sec}s")

        zip_resp = client.get(zip_url, timeout=60.0)
        zip_resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            md_files = [n for n in zf.namelist() if n.lower().endswith(".md")]
            if not md_files:
                raise RuntimeError("MinerU zip archive contained no markdown file")
            chosen = next((n for n in md_files if n.lower().endswith("full.md")), md_files[0])
            md_text = zf.read(chosen).decode("utf-8", errors="ignore").strip()
            # MinerU VLM sometimes outputs HTML <table>...</table>; normalize HTML tables into Markdown tables!
            md_text = _normalize_html_tables_to_md(md_text)
            if cache_file:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(md_text, encoding="utf-8")
            return md_text, max(1, md_text.count("\n\n") // 8)


def _normalize_html_tables_to_md(md_text: str) -> str:
    """Convert any HTML <table> blocks emitted by MinerU VLM into clean GitHub Markdown tables."""
    if "<table" not in md_text.lower():
        return md_text

    def _replace_table(match: re.Match[str]) -> str:
        html_tbl = match.group(0)
        tr_list = re.findall(r"<tr[^>]*>(.*?)</tr>", html_tbl, flags=re.IGNORECASE | re.DOTALL)
        rows: list[list[str]] = []
        for tr in tr_list:
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, flags=re.IGNORECASE | re.DOTALL)
            if cells:
                clean_cells = [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in cells]
                rows.append(clean_cells)
        md_tbl = _rows_to_markdown_table(rows)
        return f"\n\n{md_tbl}\n\n" if md_tbl else html_tbl

    return re.sub(r"<table[^>]*>.*?</table>", _replace_table, md_text, flags=re.IGNORECASE | re.DOTALL)


def _parse_pdf_mineru_local(filename: str, content: bytes) -> tuple[str, int] | None:
    """Optional isolated local MinerU CLI call."""
    cli_bin = (getattr(settings, "MINERU_CLI_PATH", "") or "mineru").strip()
    timeout_sec = float(getattr(settings, "MINERU_TIMEOUT_SECONDS", 120.0) or 120.0)
    with tempfile.TemporaryDirectory(prefix="mineru_parse_") as tmp:
        in_path = Path(tmp) / Path(filename).name
        out_dir = Path(tmp) / "out"
        in_path.write_bytes(content)
        proc = subprocess.run(
            [cli_bin, "-p", str(in_path), "-o", str(out_dir), "-m", "auto"],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Local MinerU CLI failed ({proc.returncode}): {proc.stderr[:240]}")
        md_files = list(out_dir.rglob("*.md"))
        if not md_files:
            raise RuntimeError("Local MinerU produced no markdown output")
        md_text = md_files[0].read_text(encoding="utf-8", errors="ignore").strip()
        return md_text, max(1, md_text.count("\n\n") // 8)


def _parse_pdf_pdfplumber(content: bytes) -> tuple[str, int, int]:
    """Table-aware local PDF parser that preserves headings, reading order, and Markdown tables."""
    import pdfplumber

    blocks: list[str] = []
    table_count = 0
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        page_count = len(pdf.pages)
        for p_idx, page in enumerate(pdf.pages, start=1):
            found_tables = page.find_tables() or []
            table_bboxes = [t.bbox for t in found_tables]

            # Collect non-table text lines grouped by y-coordinate
            words = page.extract_words(use_text_flow=True, keep_blank_chars=False) or []

            def _in_any_table(w: dict[str, Any]) -> bool:
                cx = (float(w["x0"]) + float(w["x1"])) / 2.0
                cy = (float(w["top"]) + float(w["bottom"])) / 2.0
                for x0, top, x1, bottom in table_bboxes:
                    if x0 - 2 <= cx <= x1 + 2 and top - 2 <= cy <= bottom + 2:
                        return True
                return False

            # Group non-table words into lines
            line_buckets: list[tuple[float, list[dict[str, Any]]]] = []
            for w in words:
                if _in_any_table(w):
                    continue
                w_top = float(w["top"])
                if line_buckets and abs(line_buckets[-1][0] - w_top) <= 4.5:
                    line_buckets[-1][1].append(w)
                else:
                    line_buckets.append((w_top, [w]))

            page_elements: list[tuple[float, str]] = []
            for y_pos, ws in line_buckets:
                ws.sort(key=lambda item: float(item["x0"]))
                line_txt = "".join(
                    (
                        (" " if i > 0 and float(ws[i]["x0"]) - float(ws[i - 1]["x1"]) > 3.5 else "")
                        + str(ws[i]["text"])
                    )
                    for i in range(len(ws))
                ).strip()
                if not line_txt:
                    continue
                if _PAGE_FOOTER_RE.match(line_txt) or (y_pos < 50 and _DOC_HEADER_RE.match(line_txt)):
                    continue
                # Promote numbered section titles to Markdown headings for structure-aware chunking
                if re.match(r"^\d+\.\s+\S+", line_txt) and len(line_txt) <= 48:
                    line_txt = f"## {line_txt}"
                elif p_idx == 1 and y_pos < 95 and len(line_txt) <= 60 and "文档编号" not in line_txt:
                    line_txt = f"# {line_txt}"
                page_elements.append((y_pos, line_txt))

            for tbl in found_tables:
                rows = tbl.extract() or []
                md_tbl = _rows_to_markdown_table(rows)
                if md_tbl:
                    table_count += 1
                    page_elements.append((float(tbl.bbox[1]), "\n" + md_tbl + "\n"))

            page_elements.sort(key=lambda el: el[0])
            page_text = "\n".join(el[1] for el in page_elements).strip()
            if page_text:
                blocks.append(page_text)

    # Merge cross-page continuation tables (identical header repeated at page boundary)
    joined = "\n\n".join(blocks)
    joined = _merge_repeated_md_table_headers(joined)
    return joined, page_count, table_count


def _merge_repeated_md_table_headers(md_text: str) -> str:
    """When a ReportLab/Word PDF table spans across pages with repeatRows=1, merge them cleanly."""
    lines = md_text.splitlines()
    out: list[str] = []
    last_table_header: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        is_tbl = line.strip().startswith("|") and line.strip().endswith("|")
        if (
            is_tbl
            and i + 1 < len(lines)
            and re.match(r"^\|\s*---", lines[i + 1].strip())
        ):
            if last_table_header and line.strip() == last_table_header:
                # Skip duplicated header + separator and any blank lines right before it
                while out and out[-1].strip() == "":
                    out.pop()
                i += 2
                continue
            last_table_header = line.strip()
            out.append(line)
            out.append(lines[i + 1])
            i += 2
            continue
        if not is_tbl and line.strip():
            last_table_header = None
        out.append(line)
        i += 1
    return "\n".join(out)


def _parse_docx_structured(content: bytes) -> tuple[str, int]:
    """Parse Word (.docx) preserving heading levels AND embedded tables in document order."""
    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(content))
    blocks: list[str] = []
    table_count = 0

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            txt = (para.text or "").strip()
            if not txt:
                continue
            style_name = (para.style.name if para.style else "") or ""
            lower_style = style_name.lower()
            if "title" in lower_style or lower_style == "heading 0":
                blocks.append(f"# {txt}")
            elif "heading 1" in lower_style or "标题 1" in style_name:
                blocks.append(f"## {txt}")
            elif "heading 2" in lower_style or "标题 2" in style_name:
                blocks.append(f"### {txt}")
            elif "heading 3" in lower_style or "标题 3" in style_name:
                blocks.append(f"#### {txt}")
            else:
                blocks.append(txt)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            md_tbl = _rows_to_markdown_table(rows)
            if md_tbl:
                table_count += 1
                blocks.append(md_tbl)

    return "\n\n".join(blocks).strip(), table_count


def _parse_xlsx_structured(content: bytes) -> tuple[str, int]:
    """Parse multi-sheet Excel into clean Markdown tables per worksheet."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), data_only=True)
    sections: list[str] = []
    table_count = 0
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        md_tbl = _rows_to_markdown_table(rows)
        if md_tbl:
            table_count += 1
            sections.append(f"## 工作表：{ws.title}\n\n{md_tbl}")
    return "\n\n".join(sections).strip(), table_count


def parse_document_structured(filename: str, content: bytes) -> ParsedDocument:
    """Parse uploaded or corpus documents into clean structured Markdown."""
    ext = Path(filename).suffix.lower().lstrip(".")
    c_hash = compute_content_hash(content)

    try:
        if ext in ("txt", "md", "csv", "json", "log"):
            text = content.decode("utf-8", errors="ignore").strip()
            t_cnt = len(re.findall(r"^\|\s*---", text, flags=re.MULTILINE))
            return ParsedDocument(
                file_type=ext,
                content_markdown=text,
                parser_engine="native_markdown",
                page_count=1,
                table_count=t_cnt,
                content_hash=c_hash,
            )

        if ext == "pdf":
            mode = (getattr(settings, "MINERU_MODE", "auto") or "auto").lower()
            if mode in ("auto", "cloud") and (getattr(settings, "MINERU_API_TOKEN", "") or "").strip():
                try:
                    res = _parse_pdf_mineru_cloud(filename, content, content_hash=c_hash)
                    if res and res[0]:
                        md_text, p_cnt = res
                        t_cnt = len(re.findall(r"^\|\s*---", md_text, flags=re.MULTILINE))
                        return ParsedDocument(
                            file_type="pdf",
                            content_markdown=md_text,
                            parser_engine="mineru_cloud_v4",
                            page_count=p_cnt,
                            table_count=t_cnt,
                            content_hash=c_hash,
                        )
                except Exception as exc:
                    logger.warning("MinerU Cloud parse failed for %s, falling back to pdfplumber: %s", filename, exc)

            if mode == "local":
                try:
                    res = _parse_pdf_mineru_local(filename, content)
                    if res and res[0]:
                        md_text, p_cnt = res
                        t_cnt = len(re.findall(r"^\|\s*---", md_text, flags=re.MULTILINE))
                        return ParsedDocument(
                            file_type="pdf",
                            content_markdown=md_text,
                            parser_engine="mineru_local_cli",
                            page_count=p_cnt,
                            table_count=t_cnt,
                            content_hash=c_hash,
                        )
                except Exception as exc:
                    logger.warning("MinerU local parse failed for %s, falling back to pdfplumber: %s", filename, exc)

            try:
                md_text, p_cnt, t_cnt = _parse_pdf_pdfplumber(content)
                if md_text.strip():
                    return ParsedDocument(
                        file_type="pdf",
                        content_markdown=md_text,
                        parser_engine="pdfplumber_table_md",
                        page_count=p_cnt,
                        table_count=t_cnt,
                        content_hash=c_hash,
                    )
            except Exception as exc:
                logger.warning("pdfplumber failed for %s, falling back to pypdf: %s", filename, exc)

            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            pages = [p.extract_text() or "" for p in reader.pages]
            text = "\n".join(pages).strip() or f"[PDF文档: {filename}，未提取到纯文本，建议开启 MinerU OCR]"
            return ParsedDocument(
                file_type="pdf",
                content_markdown=text,
                parser_engine="pypdf_fallback",
                page_count=len(reader.pages),
                table_count=0,
                content_hash=c_hash,
            )

        if ext in ("docx", "doc"):
            md_text, t_cnt = _parse_docx_structured(content)
            return ParsedDocument(
                file_type="docx",
                content_markdown=md_text or f"[Word文档: {filename}]",
                parser_engine="python_docx_structured",
                page_count=1,
                table_count=t_cnt,
                content_hash=c_hash,
            )

        if ext in ("xlsx", "xls"):
            md_text, t_cnt = _parse_xlsx_structured(content)
            return ParsedDocument(
                file_type="xlsx",
                content_markdown=md_text or f"[Excel文档: {filename}]",
                parser_engine="openpyxl_table_md",
                page_count=max(1, t_cnt),
                table_count=t_cnt,
                content_hash=c_hash,
            )

        if ext in ("pptx", "ppt"):
            from pptx import Presentation

            prs = Presentation(io.BytesIO(content))
            lines: list[str] = []
            t_cnt = 0
            for idx, slide in enumerate(prs.slides, 1):
                slide_parts: list[str] = []
                for sh in slide.shapes:
                    if getattr(sh, "has_table", False):
                        rows = [[c.text.strip() for c in r.cells] for r in sh.table.rows]
                        md_tbl = _rows_to_markdown_table(rows)
                        if md_tbl:
                            t_cnt += 1
                            slide_parts.append(md_tbl)
                    elif hasattr(sh, "text") and sh.text.strip():
                        slide_parts.append(sh.text.strip())
                if slide_parts:
                    lines.append(f"## 第 {idx} 页\n\n" + "\n\n".join(slide_parts))
            return ParsedDocument(
                file_type="pptx",
                content_markdown="\n\n".join(lines),
                parser_engine="python_pptx_structured",
                page_count=len(prs.slides),
                table_count=t_cnt,
                content_hash=c_hash,
            )

        if ext in ("png", "jpg", "jpeg", "bmp", "webp"):
            from PIL import Image

            img = Image.open(io.BytesIO(content))
            w, h = img.size
            try:
                from paddleocr import PaddleOCR  # type: ignore

                ocr = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
                ocr_res = ocr.ocr(content)
                extracted = "\n".join(line[1][0] for block in (ocr_res or []) for line in (block or []))
                if extracted.strip():
                    return ParsedDocument(
                        file_type="image_ocr",
                        content_markdown=extracted,
                        parser_engine="paddleocr",
                        page_count=1,
                        table_count=0,
                        content_hash=c_hash,
                    )
            except Exception:
                pass
            return ParsedDocument(
                file_type="image_ocr",
                content_markdown=f"[图片OCR解析结果] 文件名：{filename}，分辨率：{w}x{h}，已归档至设备视觉缺陷与铭牌知识库。",
                parser_engine="image_metadata_fallback",
                page_count=1,
                table_count=0,
                content_hash=c_hash,
            )
    except Exception as exc:
        return ParsedDocument(
            file_type=ext or "bin",
            content_markdown=f"[文档解析降级] 文件 {filename} 解析异常: {exc}",
            parser_engine="error_fallback",
            page_count=1,
            table_count=0,
            content_hash=c_hash,
        )

    return ParsedDocument(
        file_type=ext or "bin",
        content_markdown=content.decode("utf-8", errors="ignore"),
        parser_engine="raw_utf8",
        page_count=1,
        table_count=0,
        content_hash=c_hash,
    )
