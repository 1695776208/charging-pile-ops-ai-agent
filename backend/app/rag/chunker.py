"""Structure-aware Parent-Child Chunker for Enterprise RAG 2.0.

Key design principles:
  1. Markdown Heading Hierarchy Tracking: tracks H1/H2/H3 breadcrumbs and injects
     `[文档标题 > 一级标题 > 二级标题]` into every Parent & Child chunk so no chunk
     loses its governing context.
  2. Table Protection & Header Injection:
     - Small Markdown tables (<= parent_max_chars) stay intact as a single Parent chunk.
     - Large tables are split by row groups (default 5 rows/parent) with the Markdown
       header row re-injected at the top of every split chunk.
     - Table Child chunks serialize each row (or 2-row group) into `列名: 值` natural
       key-value form so both Dense Vector and BM25 pinpoint exact fault codes / specs.
  3. Sentence-Boundary Prose Splitting:
     - Prose Parent chunks target 650~1000 chars within the same section.
     - Child chunks split along Chinese/English sentence boundaries (180~260 chars,
       45 chars overlap) and link to `parent_id`.
"""
from __future__ import annotations

import re
from typing import Any

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_TABLE_SEP_RE = re.compile(r"^\|\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?$")
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?；;\n])")


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.replace("\\|", "|").strip() for c in stripped.split("|")]


def _format_breadcrumb(doc_title: str, headings: list[str]) -> str:
    parts = [p.strip() for p in [doc_title, *headings] if p and p.strip()]
    # Deduplicate adjacent identical titles (e.g. doc_title == H1)
    deduped: list[str] = []
    for p in parts:
        if not deduped or (p != deduped[-1] and p not in deduped[-1]):
            deduped.append(p)
    return " > ".join(deduped) if deduped else "未命名章节"


def _parse_markdown_blocks(md_text: str) -> list[dict[str, Any]]:
    """Segment Markdown into ordered heading-scoped prose and table blocks."""
    lines = (md_text or "").replace("\r\n", "\n").splitlines()
    heading_stack: dict[int, str] = {}
    blocks: list[dict[str, Any]] = []
    prose_buf: list[str] = []

    def _current_headings() -> list[str]:
        return [heading_stack[lvl] for lvl in sorted(heading_stack.keys())]

    def _flush_prose() -> None:
        nonlocal prose_buf
        txt = "\n".join(prose_buf).strip()
        if txt:
            blocks.append({"type": "prose", "headings": _current_headings(), "text": txt})
        prose_buf = []

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Check heading
        m = _HEADING_RE.match(stripped)
        if m:
            _flush_prose()
            level = len(m.group(1))
            title = m.group(2).strip()
            heading_stack[level] = title
            for deeper in [k for k in heading_stack if k > level]:
                del heading_stack[deeper]
            i += 1
            continue

        # Check Markdown table start
        if (
            stripped.startswith("|")
            and i + 1 < len(lines)
            and _TABLE_SEP_RE.match(lines[i + 1].strip())
        ):
            _flush_prose()
            header_line = stripped
            sep_line = lines[i + 1].strip()
            headers = _split_md_row(header_line)
            data_lines: list[str] = []
            data_rows: list[list[str]] = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                row_line = lines[j].strip()
                if not _TABLE_SEP_RE.match(row_line):
                    data_lines.append(row_line)
                    data_rows.append(_split_md_row(row_line))
                j += 1
            blocks.append(
                {
                    "type": "table",
                    "headings": _current_headings(),
                    "header_line": header_line,
                    "sep_line": sep_line,
                    "headers": headers,
                    "data_lines": data_lines,
                    "data_rows": data_rows,
                }
            )
            i = j
            continue

        if stripped == "":
            _flush_prose()
        else:
            prose_buf.append(line)
        i += 1

    _flush_prose()
    return blocks


def _split_sentences(text: str, max_chars: int, overlap: int) -> list[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    sentences = [s.strip() for s in _SENT_SPLIT_RE.split(clean) if s.strip()]
    pieces: list[str] = []
    buf = ""
    for sent in sentences:
        if len(buf) + len(sent) <= max_chars:
            buf = (buf + sent) if not buf else (buf + sent)
        else:
            if buf:
                pieces.append(buf.strip())
            while len(sent) > max_chars:
                pieces.append(sent[:max_chars].strip())
                sent = sent[max(1, max_chars - overlap) :]
            buf = sent
    if buf.strip():
        pieces.append(buf.strip())

    if overlap > 0 and len(pieces) > 1:
        with_overlap = [pieces[0]]
        for idx in range(1, len(pieces)):
            tail = pieces[idx - 1][-overlap:]
            with_overlap.append((tail + pieces[idx])[: max_chars + overlap])
        return with_overlap
    return pieces


def build_parent_child_chunks(
    text: str,
    *,
    doc_title: str = "",
    parent_max_chars: int = 950,
    child_max_chars: int = 240,
    child_overlap: int = 45,
    table_parent_rows: int = 6,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build aligned Parent Chunks (for LLM context) and Child Chunks (for Vector + BM25).

    Returns:
        (parent_chunks, child_chunks)
    """
    raw = (text or "").strip()
    if not raw:
        return [], []

    blocks = _parse_markdown_blocks(raw)
    if not blocks:
        blocks = [{"type": "prose", "headings": [], "text": raw}]

    parents: list[dict[str, Any]] = []
    children: list[dict[str, Any]] = []
    p_seq = 0
    c_seq = 0

    # Group consecutive prose blocks under the same section path into parent chunks
    idx = 0
    while idx < len(blocks):
        blk = blocks[idx]
        section_path = _format_breadcrumb(doc_title, blk["headings"])

        if blk["type"] == "table":
            headers = blk["headers"]
            data_lines = blk["data_lines"]
            data_rows = blk["data_rows"]
            header_prefix = f"{blk['header_line']}\n{blk['sep_line']}"

            # Decide whether whole table fits in one parent chunk or needs row-batch header injection
            full_table_md = header_prefix + ("\n" + "\n".join(data_lines) if data_lines else "")
            if len(full_table_md) <= parent_max_chars or len(data_rows) <= table_parent_rows:
                row_groups = [(data_lines, data_rows)]
            else:
                row_groups = [
                    (data_lines[s : s + table_parent_rows], data_rows[s : s + table_parent_rows])
                    for s in range(0, len(data_rows), table_parent_rows)
                ]

            for g_lines, g_rows in row_groups:
                p_seq += 1
                parent_id = f"p-{p_seq:03d}"
                parent_md = f"[{section_path}]\n{header_prefix}\n" + "\n".join(g_lines)
                parents.append(
                    {
                        "parent_id": parent_id,
                        "section_path": section_path,
                        "chunk_type": "table",
                        "text": parent_md,
                    }
                )
                # Build crisp key-value Child chunks per row (so fault codes/parameters match cleanly!)
                for r_vals in g_rows:
                    pairs = []
                    for col_i, val in enumerate(r_vals):
                        if not val:
                            continue
                        col_name = headers[col_i] if col_i < len(headers) else f"列{col_i + 1}"
                        pairs.append(f"{col_name}: {val}")
                    if not pairs:
                        continue
                    c_seq += 1
                    row_sentence = " | ".join(pairs)
                    children.append(
                        {
                            "chunk_id": f"c-{c_seq:04d}",
                            "parent_id": parent_id,
                            "section_path": section_path,
                            "chunk_type": "table_row",
                            "text": f"[{section_path}] {row_sentence}",
                        }
                    )
            idx += 1
            continue

        # Prose block(s): merge adjacent prose blocks sharing the same section_path up to parent_max_chars
        merged_paras: list[str] = [blk["text"]]
        j = idx + 1
        while (
            j < len(blocks)
            and blocks[j]["type"] == "prose"
            and _format_breadcrumb(doc_title, blocks[j]["headings"]) == section_path
        ):
            merged_paras.append(blocks[j]["text"])
            j += 1

        section_text = "\n\n".join(merged_paras)
        parent_texts = _split_sentences(section_text, max_chars=parent_max_chars, overlap=80)
        for p_txt in parent_texts:
            p_seq += 1
            parent_id = f"p-{p_seq:03d}"
            full_parent = f"[{section_path}]\n{p_txt}"
            parents.append(
                {
                    "parent_id": parent_id,
                    "section_path": section_path,
                    "chunk_type": "prose",
                    "text": full_parent,
                }
            )
            child_pieces = _split_sentences(p_txt, max_chars=child_max_chars, overlap=child_overlap)
            for c_txt in child_pieces:
                c_seq += 1
                children.append(
                    {
                        "chunk_id": f"c-{c_seq:04d}",
                        "parent_id": parent_id,
                        "section_path": section_path,
                        "chunk_type": "prose",
                        "text": f"[{section_path}] {c_txt}",
                    }
                )
        idx = j

    return parents, children
