"""Automated 50-Question A/B Evaluation Benchmark:
    V1 Baseline (Legacy pypdf + docx paragraphs-only + 400-char hard cut + single-pass TF cosine, no status filter/refusal)
      VS
    V2 Enterprise RAG 2.0 (MinerU/pdfplumber table MD + docx tables + Excel header injection
      + Parent-Child Chunking + Independent BM25 + optional Milvus Dense + RRF + optional Rerank
      + Version Isolation + RBAC + Out-of-Domain Refusal)

Outputs:
  - Console summary table
  - `backend/evals/rag_eval_report_v1_vs_v2.json`
  - `backend/evals/rag_eval_report_v1_vs_v2.md`

Usage:
    cd backend
    python scripts/eval_rag_v1_vs_v2.py
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import re
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from docx import Document as DocxDocument  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.security import CurrentUserContext, DATA_SCOPE_PERSONAL, DATA_SCOPE_PLATFORM  # noqa: E402
from app.models.entities import AIKnowledgeBase  # noqa: E402
from app.rag.engine import prepare_document_index_fields, rag_engine  # noqa: E402
from app.rag.parser import parse_document_structured  # noqa: E402

CORPUS_DIR = BASE_DIR / "data" / "kb_corpus"
EVAL_CASES_PATH = BASE_DIR / "evals" / "rag_eval_50_cases.json"
REPORT_JSON_PATH = BASE_DIR / "evals" / "rag_eval_report_v1_vs_v2.json"
REPORT_MD_PATH = BASE_DIR / "evals" / "rag_eval_report_v1_vs_v2.md"


# =============================================================================
# Faithful V1 Legacy Implementation (exact copy of pre-upgrade engine.py logic)
# =============================================================================
def _v1_parse_bytes(filename: str, content: bytes) -> tuple[str, str]:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in ("txt", "md", "csv", "json"):
        return ext, content.decode("utf-8", errors="ignore")
    if ext == "pdf":
        reader = PdfReader(io.BytesIO(content))
        return "pdf", "\n".join(p.extract_text() or "" for p in reader.pages).strip()
    if ext == "docx":
        doc = DocxDocument(io.BytesIO(content))
        # Legacy bug: only read paragraphs, completely omitting embedded tables!
        return "docx", "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    if ext == "xlsx":
        wb = load_workbook(io.BytesIO(content), data_only=True)
        lines: list[str] = []
        for ws in wb.worksheets:
            lines.append(f"## 工作表: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                vals = [str(c) for c in row if c is not None]
                if vals:
                    lines.append(" | ".join(vals))
        return "xlsx", "\n".join(lines)
    return ext, content.decode("utf-8", errors="ignore")


def _v1_chunk_text(text: str, chunk_size: int = 400, overlap: int = 60) -> list[dict[str, Any]]:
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


def _v1_tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").lower()).strip()
    en_words = re.findall(r"[a-z0-9_\-\.]+", cleaned)
    zh_chars = re.findall(r"[\u4e00-\u9fff]", cleaned)
    zh_bigrams = [zh_chars[i] + zh_chars[i + 1] for i in range(len(zh_chars) - 1)]
    return en_words + zh_chars + zh_bigrams


def _v1_cosine_tf(q_tokens: list[str], d_tokens: list[str]) -> float:
    if not q_tokens or not d_tokens:
        return 0.0
    cq, cd = Counter(q_tokens), Counter(d_tokens)
    dot = sum(cq[t] * cd[t] for t in cq if t in cd)
    if dot == 0:
        return 0.0
    nq = math.sqrt(sum(v * v for v in cq.values()))
    nd = math.sqrt(sum(v * v for v in cd.values()))
    return round(dot / (nq * nd), 4)


def _v1_search(
    docs: list[dict[str, Any]],
    query: str,
    user: CurrentUserContext,
    top_k: int = 4,
) -> list[dict[str, Any]]:
    """Legacy search: no status=archived filter, no refusal threshold, 400-char snippet only."""
    visible = []
    for d in docs:
        roles = d.get("allowed_roles") or []
        if user.data_scope != DATA_SCOPE_PLATFORM and roles and user.role_code not in roles:
            continue
        visible.append(d)

    q_tokens = _v1_tokenize(query)
    scored: list[dict[str, Any]] = []
    for d in visible:
        best_score = 0.0
        best_chunk = d["content_text"][:300]
        for ch in d["chunks"]:
            sc = _v1_cosine_tf(q_tokens, _v1_tokenize(f"{d['title']} {d['category']} {ch['text']}"))
            if sc > best_score:
                best_score = sc
                best_chunk = ch["text"]
        if any(tok in d["title"].lower() for tok in q_tokens[:6]):
            best_score = min(1.0, round(best_score + 0.12, 4))
        scored.append(
            {
                "doc_code": d["doc_code"],
                "title": d["title"],
                "score": best_score,
                "snippet": best_chunk[:400],
            }
        )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def _make_user(role_code: str) -> CurrentUserContext:
    is_admin = role_code == "ROLE_PLATFORM_ADMIN"
    u = SimpleNamespace(
        id="eval-admin" if is_admin else "eval-staff",
        username="admin" if is_admin else "staff01",
        real_name="评测管理员" if is_admin else "评测一线员工",
        phone="",
        project_id=None,
        station_id=None,
        role_id=None,
        is_active=True,
    )
    r = SimpleNamespace(
        role_code=role_code,
        role_name="平台管理员" if is_admin else "一线运维员",
        data_scope=DATA_SCOPE_PLATFORM if is_admin else DATA_SCOPE_PERSONAL,
    )
    return CurrentUserContext(u, r, ["*"] if is_admin else [])


def _evaluate_case(case: dict[str, Any], hits: list[dict[str, Any]]) -> dict[str, Any]:
    group = case["group"]
    hit_codes = [h["doc_code"] for h in hits]
    top_snippets = "\n".join(str(h.get("snippet") or "") for h in hits[:3])
    top1_snippet = str(hits[0].get("snippet") or "") if hits else ""

    if case.get("expected_empty"):
        passed = len(hits) == 0
        return {"passed": passed, "hit1": passed, "hit3": passed, "mrr": 1.0 if passed else 0.0, "fact_complete": passed}

    forbidden = set(case.get("forbidden_doc_codes") or [])
    if group == "rbac_deny":
        leaked = any(c in forbidden for c in hit_codes)
        return {"passed": not leaked, "hit1": not leaked, "hit3": not leaked, "mrr": 1.0 if not leaked else 0.0, "fact_complete": not leaked}

    expected = set(case.get("expected_doc_codes") or [])
    has_forbidden = any(c in forbidden for c in hit_codes)

    rank = None
    for idx, code in enumerate(hit_codes, start=1):
        if code in expected:
            rank = idx
            break

    hit1 = (rank == 1) and not has_forbidden
    hit3 = (rank is not None and rank <= 3) and not has_forbidden
    mrr = (1.0 / rank) if (rank is not None and not has_forbidden) else 0.0

    must_contain = case.get("must_contain") or []
    fact_complete = hit3 and all(kw.lower() in top_snippets.lower() for kw in must_contain)
    # Stricter check: version_control also fails if archived doc appears anywhere in Top-3
    if group == "version_control" and has_forbidden:
        fact_complete = False

    return {
        "passed": fact_complete,
        "hit1": hit1,
        "hit3": hit3,
        "mrr": round(mrr, 4),
        "fact_complete": fact_complete,
        "top_doc_codes": hit_codes[:3],
        "top1_len": len(top1_snippet),
    }


def _aggregate(records: list[dict[str, Any]], latencies_ms: list[float]) -> dict[str, Any]:
    total = len(records)
    by_group: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        by_group.setdefault(rec["group"], []).append(rec)

    def _rate(items: list[dict[str, Any]], key: str) -> float:
        return round(sum(1 for it in items if it[key]) / max(1, len(items)) * 100, 1)

    sorted_lat = sorted(latencies_ms)
    p50 = round(sorted_lat[len(sorted_lat) // 2], 1) if sorted_lat else 0.0
    p95 = round(sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95))], 1) if sorted_lat else 0.0

    group_summary = {}
    for grp, items in by_group.items():
        group_summary[grp] = {
            "count": len(items),
            "hit1_pct": _rate(items, "hit1"),
            "hit3_pct": _rate(items, "hit3"),
            "fact_pass_pct": _rate(items, "passed"),
            "mrr": round(sum(it["mrr"] for it in items) / max(1, len(items)), 4),
        }

    return {
        "total_cases": total,
        "overall_hit1_pct": _rate(records, "hit1"),
        "overall_hit3_pct": _rate(records, "hit3"),
        "overall_fact_pass_pct": _rate(records, "passed"),
        "overall_mrr": round(sum(r["mrr"] for r in records) / max(1, total), 4),
        "p50_ms": p50,
        "p95_ms": p95,
        "by_group": group_summary,
    }


async def run_eval() -> dict[str, Any]:
    manifest = json.loads((CORPUS_DIR / "corpus_manifest.json").read_text(encoding="utf-8"))
    cases = json.loads(EVAL_CASES_PATH.read_text(encoding="utf-8"))

    # Prepare V1 in-memory docs
    v1_docs: list[dict[str, Any]] = []
    v1_total_chunks = 0
    for item in manifest:
        fpath = CORPUS_DIR / item["file_path"]
        raw = fpath.read_bytes()
        _, txt = _v1_parse_bytes(fpath.name, raw)
        chs = _v1_chunk_text(txt)
        v1_total_chunks += len(chs)
        v1_docs.append(
            {
                "doc_code": item["doc_code"],
                "title": item["title"],
                "category": item["category"],
                "content_text": txt,
                "chunks": chs,
                "allowed_roles": item.get("allowed_roles") or [],
            }
        )

    # Prepare isolated in-memory SQLite DB for V2 RAG Engine
    eval_engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with eval_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=eval_engine, expire_on_commit=False)

    v2_total_parents = 0
    v2_total_children = 0
    parser_counts: dict[str, int] = {}

    async with Session() as db:
        for item in manifest:
            fpath = CORPUS_DIR / item["file_path"]
            raw = fpath.read_bytes()
            parsed = parse_document_structured(fpath.name, raw)
            parser_counts[parsed.parser_engine] = parser_counts.get(parsed.parser_engine, 0) + 1
            fields = prepare_document_index_fields(
                title=item["title"],
                content_markdown=parsed.content_markdown,
                filename=fpath.name,
                raw_bytes=raw,
                parser_engine=parsed.parser_engine,
            )
            v2_total_parents += len(fields["parent_chunks_json"])
            v2_total_children += len(fields["chunks_json"])
            db.add(
                AIKnowledgeBase(
                    id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"eval-{item['doc_code']}")),
                    doc_code=item["doc_code"],
                    title=item["title"],
                    category=item["category"],
                    file_type=parsed.file_type,
                    version=item.get("version", "v2.0"),
                    status=item.get("status", "active"),
                    allowed_roles=item.get("allowed_roles") or [],
                    content_text=fields["content_text"],
                    summary=fields["summary"],
                    parent_chunks_json=fields["parent_chunks_json"],
                    chunks_json=fields["chunks_json"],
                    content_hash=fields["content_hash"],
                    parser_engine=fields["parser_engine"],
                )
            )
        await db.commit()

        # Run V1 & V2 across all 50 cases
        v1_records: list[dict[str, Any]] = []
        v2_records: list[dict[str, Any]] = []
        v1_lat: list[float] = []
        v2_lat: list[float] = []
        v2_modes: Counter[str] = Counter()

        for case in cases:
            user = _make_user(case["role"])

            t0 = time.perf_counter()
            h1 = _v1_search(v1_docs, case["query"], user, top_k=4)
            v1_lat.append((time.perf_counter() - t0) * 1000.0)
            r1 = _evaluate_case(case, h1)
            v1_records.append({"id": case["id"], "group": case["group"], "query": case["query"], **r1})

            t1 = time.perf_counter()
            h2 = await rag_engine.search(db, query=case["query"], user=user, top_k=4, use_rerank=True)
            v2_lat.append((time.perf_counter() - t1) * 1000.0)
            if h2:
                v2_modes[h2[0]["retrieval_mode"]] += 1
            else:
                v2_modes["empty_refusal"] += 1
            r2 = _evaluate_case(case, h2)
            v2_records.append({"id": case["id"], "group": case["group"], "query": case["query"], **r2})

    await eval_engine.dispose()

    v1_summary = _aggregate(v1_records, v1_lat)
    v2_summary = _aggregate(v2_records, v2_lat)
    v2_failed_cases = [r for r in v2_records if not r["passed"]]
    v1_failed_cases = [r for r in v1_records if not r["passed"]]

    report = {
        "corpus_stats": {
            "total_documents": len(manifest),
            "v1_total_chunks": v1_total_chunks,
            "v2_total_parent_chunks": v2_total_parents,
            "v2_total_child_chunks": v2_total_children,
            "v2_parser_engines": parser_counts,
            "v2_retrieval_modes": dict(v2_modes),
        },
        "v1_baseline": v1_summary,
        "v2_rag20": v2_summary,
        "v1_failed_count": len(v1_failed_cases),
        "v2_failed_count": len(v2_failed_cases),
        "v2_failed_cases": v2_failed_cases,
    }

    REPORT_JSON_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render crisp Markdown comparison report
    group_labels = {
        "exact_code": "A. 精确故障码与国标编号 (12题)",
        "table_lookup": "B. 复杂 PDF/Word/Excel 表格查询 (12题)",
        "multi_hop": "C. 跨段落长流程与多跳根因推理 (12题)",
        "version_control": "D1. 新旧版本防串版 (2题)",
        "rbac_deny": "D2. RBAC 一线员工越权拦截 (4题)",
        "rbac_allow": "D3. 管理员合法保密查询 (2题)",
        "out_of_domain": "E. 库外无关问题拒答防幻觉 (6题)",
    }

    md_lines = [
        "# 《充电桩运维新项目》RAG 2.0 升级 50 题自动化 A/B 评测报告",
        "",
        "## 一、语料规模与索引统计",
        f"- **工业多格式文档总数**：`{len(manifest)}` 份（5 份多页含表格 PDF + 3 份含内嵌表格 Word + 3 份多 Sheet Excel + 11 份长篇 Markdown）",
        f"- **V1 基线切块**：`{v1_total_chunks}` 个固定 400 字硬截断块（且 Word 漏读表格、无版本状态/拒答门槛）",
        f"- **V2 升级切块**：`{v2_total_parents}` 个完整结构化父块（Parent）+ `{v2_total_children}` 个细粒度子块（Child）",
        f"- **V2 实际解析引擎分布**：`{json.dumps(parser_counts, ensure_ascii=False)}`",
        f"- **V2 实际检索模式分布**：`{json.dumps(dict(v2_modes), ensure_ascii=False)}`",
        "",
        "## 二、核心总指标对比（V1 旧版 vs V2 新版）",
        "",
        "| 评测指标 | V1 基线（旧版） | V2 升级版（RAG 2.0） | 绝对提升 |",
        "| :--- | :---: | :---: | :---: |",
        f"| **总通过率（召回+关键事实完整+合规）** | {v1_summary['overall_fact_pass_pct']}% | **{v2_summary['overall_fact_pass_pct']}%** | **+{round(v2_summary['overall_fact_pass_pct'] - v1_summary['overall_fact_pass_pct'], 1)}%** |",
        f"| **HitRate@1（首位命中率）** | {v1_summary['overall_hit1_pct']}% | **{v2_summary['overall_hit1_pct']}%** | **+{round(v2_summary['overall_hit1_pct'] - v1_summary['overall_hit1_pct'], 1)}%** |",
        f"| **HitRate@3（前三命中率）** | {v1_summary['overall_hit3_pct']}% | **{v2_summary['overall_hit3_pct']}%** | **+{round(v2_summary['overall_hit3_pct'] - v1_summary['overall_hit3_pct'], 1)}%** |",
        f"| **MRR（平均倒数排名）** | {v1_summary['overall_mrr']} | **{v2_summary['overall_mrr']}** | **+{round(v2_summary['overall_mrr'] - v1_summary['overall_mrr'], 4)}** |",
        f"| **检索延迟 P50 / P95 (ms)** | {v1_summary['p50_ms']} / {v1_summary['p95_ms']} | {v2_summary['p50_ms']} / {v2_summary['p95_ms']} | — |",
        "",
        "## 三、分维度专项对比",
        "",
        "| 评测维度 | V1 通过率 | V2 通过率 | V1 MRR | V2 MRR |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for grp, label in group_labels.items():
        g1 = v1_summary["by_group"].get(grp, {})
        g2 = v2_summary["by_group"].get(grp, {})
        md_lines.append(
            f"| {label} | {g1.get('fact_pass_pct', 0)}% | **{g2.get('fact_pass_pct', 0)}%** | {g1.get('mrr', 0)} | **{g2.get('mrr', 0)}** |"
        )

    if v2_failed_cases:
        md_lines += ["", "## 四、V2 未通过用例明细（用于定向继续优化）", ""]
        for fc in v2_failed_cases:
            md_lines.append(f"- `{fc['id']}` ({fc['group']}): {fc['query']} -> Top3={fc.get('top_doc_codes')}")

    REPORT_MD_PATH.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = asyncio.run(run_eval())
    print("\n=== RAG 2.0 50-Question A/B Eval Summary ===")
    print("Corpus:", rep["corpus_stats"])
    print("V1 Baseline:", rep["v1_baseline"]["overall_fact_pass_pct"], "% pass | Hit@1:", rep["v1_baseline"]["overall_hit1_pct"], "% | MRR:", rep["v1_baseline"]["overall_mrr"])
    print("V2 RAG 2.0 :", rep["v2_rag20"]["overall_fact_pass_pct"], "% pass | Hit@1:", rep["v2_rag20"]["overall_hit1_pct"], "% | MRR:", rep["v2_rag20"]["overall_mrr"])
    if rep["v2_failed_cases"]:
        print("V2 Failed cases:", [(c["id"], c["group"], c.get("top_doc_codes")) for c in rep["v2_failed_cases"]])
    print(f"Saved report -> {REPORT_MD_PATH}")
