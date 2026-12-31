"""4-Tier Enterprise RAG Ablation Study across 80 Questions
(50 Standard Regression + 30 Adversarial Hard Set):

  Tier 1: V1_Legacy        (pypdf + docx-no-tables + 400-char hard cut + single-pass TF cosine)
  Tier 2: V2a_BM25_Parent  (MinerU Cloud VLM + Parent-Child + Independent BM25 only)
  Tier 3: V2b_Hybrid_RRF   (MinerU Cloud VLM + Parent-Child + Independent BM25 + LIVE Milvus BGE-M3 + RRF)
  Tier 4: V2c_Full_Rerank  (MinerU Cloud VLM + Parent-Child + BM25 + LIVE Milvus BGE-M3 + RRF + LIVE bge-reranker-v2-m3)

Runs against the LIVE ingested `charging_ops.db` + LIVE Zilliz Cloud collection `charging_ops_kb`
so vector search, BM25, RRF, and Cross-Encoder Reranker are all measured under real production wiring!

Usage:
    cd backend
    python scripts/eval_rag_ablation.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import AsyncSessionLocal, init_db  # noqa: E402
from app.core.security import CurrentUserContext, DATA_SCOPE_PERSONAL, DATA_SCOPE_PLATFORM  # noqa: E402
from app.models.entities import AIKnowledgeBase  # noqa: E402
from app.rag import vector_store  # noqa: E402
from app.rag.engine import rag_engine  # noqa: E402
from scripts.eval_rag_v1_vs_v2 import _v1_chunk_text, _v1_parse_bytes, _v1_search  # noqa: E402

CORPUS_DIR = BASE_DIR / "data" / "kb_corpus"
STD_CASES_PATH = BASE_DIR / "evals" / "rag_eval_50_cases.json"
HARD_CASES_PATH = BASE_DIR / "evals" / "rag_eval_hard_30_cases.json"
REPORT_MD_PATH = BASE_DIR / "evals" / "rag_ablation_80_report.md"
REPORT_JSON_PATH = BASE_DIR / "evals" / "rag_ablation_80_report.json"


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
    top_snippets = "\n".join(str(h.get("snippet") or "") for h in hits[:4])

    if case.get("expected_empty"):
        passed = len(hits) == 0
        return {
            "passed": passed,
            "hit1": passed,
            "hit4": passed,
            "mrr": 1.0 if passed else 0.0,
            "top_doc_codes": hit_codes[:4],
            "top_scores": [h.get("score") for h in hits[:3]],
            "top_reranks": [h.get("rerank_score") for h in hits[:3]],
        }

    forbidden = set(case.get("forbidden_doc_codes") or [])
    if group == "rbac_deny" or (group == "legacy_bait_distractor" and not case.get("expected_doc_codes") and forbidden):
        leaked = any(c in forbidden for c in hit_codes)
        return {
            "passed": not leaked,
            "hit1": not leaked,
            "hit4": not leaked,
            "mrr": 1.0 if not leaked else 0.0,
            "top_doc_codes": hit_codes[:4],
        }

    expected = set(case.get("expected_doc_codes") or [])
    has_forbidden = any(c in forbidden for c in hit_codes)

    rank = None
    for idx, code in enumerate(hit_codes, start=1):
        if code in expected:
            rank = idx
            break

    hit1 = (rank == 1) and not has_forbidden
    if case.get("require_all_docs"):
        hit4 = expected.issubset(set(hit_codes[:4])) and not has_forbidden
    else:
        hit4 = (rank is not None and rank <= 4) and not has_forbidden

    mrr = (1.0 / rank) if (rank is not None and not has_forbidden) else 0.0
    must_contain = case.get("must_contain") or []
    fact_ok = hit4 and all(kw.lower() in top_snippets.lower() for kw in must_contain)
    if has_forbidden:
        fact_ok = False

    return {
        "passed": fact_ok,
        "hit1": hit1,
        "hit4": hit4,
        "mrr": round(mrr, 4),
        "top_doc_codes": hit_codes[:4],
        "missing_keywords": [kw for kw in must_contain if kw.lower() not in top_snippets.lower()],
        "missing_docs": sorted(expected - set(hit_codes[:4])) if case.get("require_all_docs") else [],
    }


def _summarize(records: list[dict[str, Any]], latencies: list[float]) -> dict[str, Any]:
    def _calc(items: list[dict[str, Any]]) -> dict[str, Any]:
        n = max(1, len(items))
        return {
            "count": len(items),
            "pass_pct": round(sum(1 for x in items if x["passed"]) / n * 100, 1),
            "hit1_pct": round(sum(1 for x in items if x["hit1"]) / n * 100, 1),
            "hit4_pct": round(sum(1 for x in items if x["hit4"]) / n * 100, 1),
            "mrr": round(sum(x["mrr"] for x in items) / n, 4),
        }

    std_items = [r for r in records if r["suite"] == "std50"]
    hard_items = [r for r in records if r["suite"] == "hard30"]
    by_group: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_group.setdefault(r["group"], []).append(r)

    s_lat = sorted(latencies)
    p50 = round(s_lat[len(s_lat) // 2], 1) if s_lat else 0.0
    p95 = round(s_lat[min(len(s_lat) - 1, int(len(s_lat) * 0.95))], 1) if s_lat else 0.0

    return {
        "all80": _calc(records),
        "std50": _calc(std_items),
        "hard30": _calc(hard_items),
        "by_group": {g: _calc(its) for g, its in by_group.items()},
        "p50_ms": p50,
        "p95_ms": p95,
        "failed": [r for r in records if not r["passed"]],
    }


async def run_ablation() -> dict[str, Any]:
    await init_db()
    manifest = json.loads((CORPUS_DIR / "corpus_manifest.json").read_text(encoding="utf-8"))
    std_cases = [{**c, "suite": "std50"} for c in json.loads(STD_CASES_PATH.read_text(encoding="utf-8"))]
    hard_cases = [{**c, "suite": "hard30"} for c in json.loads(HARD_CASES_PATH.read_text(encoding="utf-8"))]
    all_cases = std_cases + hard_cases

    # Prepare V1 Legacy corpus
    v1_docs = []
    for item in manifest:
        fpath = CORPUS_DIR / item["file_path"]
        _, txt = _v1_parse_bytes(fpath.name, fpath.read_bytes())
        v1_docs.append(
            {
                "doc_code": item["doc_code"],
                "title": item["title"],
                "category": item["category"],
                "content_text": txt,
                "chunks": _v1_chunk_text(txt),
                "allowed_roles": item.get("allowed_roles") or [],
            }
        )

    tiers: dict[str, dict[str, Any]] = {}
    orig_is_enabled = vector_store.is_enabled

    async with AsyncSessionLocal() as db:
        db_docs = (await db.execute(select(AIKnowledgeBase))).scalars().all()
        parser_dist = Counter(getattr(d, "parser_engine", "unknown") for d in db_docs)
        vec_status = await rag_engine.vector_status()

        # 1. V1_Legacy
        rec_v1, lat_v1 = [], []
        for c in all_cases:
            user = _make_user(c["role"])
            t0 = time.perf_counter()
            hits = _v1_search(v1_docs, c["query"], user, top_k=4)
            lat_v1.append((time.perf_counter() - t0) * 1000.0)
            rec_v1.append({"id": c["id"], "suite": c["suite"], "group": c["group"], "query": c["query"], **_evaluate_case(c, hits)})
        tiers["V1_Legacy"] = _summarize(rec_v1, lat_v1)

        # 2. V2a_BM25_Parent (disable vector store & rerank; cold uncached BM25-snapshot benchmark)
        vector_store.is_enabled = lambda: False  # type: ignore[assignment]
        rag_engine.invalidate_cache()
        rec_2a, lat_2a = [], []
        for c in all_cases:
            user = _make_user(c["role"])
            t0 = time.perf_counter()
            hits = await rag_engine.search(
                db, query=c["query"], user=user, top_k=4, use_rerank=False, adaptive_routing=False, use_cache=False
            )
            lat_2a.append((time.perf_counter() - t0) * 1000.0)
            rec_2a.append({"id": c["id"], "suite": c["suite"], "group": c["group"], "query": c["query"], **_evaluate_case(c, hits)})
        tiers["V2a_BM25_Parent"] = _summarize(rec_2a, lat_2a)

        # Restore real vector_store.is_enabled
        vector_store.is_enabled = orig_is_enabled

        # 3. V2b_Hybrid_RRF (Cached BM25 + LIVE Milvus BGE-M3 in parallel + RRF, no Rerank)
        rec_2b, lat_2b = [], []
        modes_2b: Counter[str] = Counter()
        for c in all_cases:
            user = _make_user(c["role"])
            t0 = time.perf_counter()
            hits = await rag_engine.search(
                db, query=c["query"], user=user, top_k=4, use_rerank=False, adaptive_routing=False, use_cache=False
            )
            lat_2b.append((time.perf_counter() - t0) * 1000.0)
            modes_2b[hits[0]["retrieval_mode"] if hits else "empty_refusal"] += 1
            rec_2b.append({"id": c["id"], "suite": c["suite"], "group": c["group"], "query": c["query"], **_evaluate_case(c, hits)})
        tiers["V2b_Hybrid_RRF"] = _summarize(rec_2b, lat_2b)

        # 4. V2c_Full_Rerank (Cached BM25 || LIVE Milvus BGE-M3 + RRF + Pruned Top-8 bge-reranker-v2-m3, no Fast Path)
        rec_2c, lat_2c = [], []
        modes_2c: Counter[str] = Counter()
        for c in all_cases:
            user = _make_user(c["role"])
            t0 = time.perf_counter()
            hits = await rag_engine.search(
                db, query=c["query"], user=user, top_k=4, use_rerank=True, adaptive_routing=False, use_cache=False
            )
            lat_2c.append((time.perf_counter() - t0) * 1000.0)
            modes_2c[hits[0]["retrieval_mode"] if hits else "empty_refusal"] += 1
            rec_2c.append({"id": c["id"], "suite": c["suite"], "group": c["group"], "query": c["query"], **_evaluate_case(c, hits)})
        tiers["V2c_Full_Rerank"] = _summarize(rec_2c, lat_2c)

        # 5. V3_Adaptive_Full (V3 Production Default: BM25 Cache + asyncio.gather + Adaptive Fast Path + Pruned Top-8 Rerank)
        rec_v3, lat_v3 = [], []
        modes_v3: Counter[str] = Counter()
        fast_lats: list[float] = []
        slow_lats: list[float] = []
        for c in all_cases:
            user = _make_user(c["role"])
            t0 = time.perf_counter()
            hits = await rag_engine.search(
                db, query=c["query"], user=user, top_k=4, use_rerank=True, adaptive_routing=True, use_cache=False
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            lat_v3.append(elapsed_ms)
            mode_lbl = hits[0]["retrieval_mode"] if hits else "empty_refusal"
            modes_v3[mode_lbl] += 1
            if hits and hits[0].get("routing_path") == "fast_exact_code":
                fast_lats.append(elapsed_ms)
            else:
                slow_lats.append(elapsed_ms)
            rec_v3.append({"id": c["id"], "suite": c["suite"], "group": c["group"], "query": c["query"], **_evaluate_case(c, hits)})
        tiers["V3_Adaptive_Full"] = _summarize(rec_v3, lat_v3)
        tiers["V3_Adaptive_Full"]["fast_path_count"] = len(fast_lats)
        tiers["V3_Adaptive_Full"]["fast_path_p50_ms"] = round(sorted(fast_lats)[len(fast_lats) // 2], 1) if fast_lats else 0.0
        tiers["V3_Adaptive_Full"]["slow_path_p50_ms"] = round(sorted(slow_lats)[len(slow_lats) // 2], 1) if slow_lats else 0.0

    report = {
        "db_doc_count": len(db_docs),
        "parser_distribution": dict(parser_dist),
        "vector_status": {k: v for k, v in vec_status.items() if k != "milvus_uri"},
        "v2b_modes": dict(modes_2b),
        "v2c_modes": dict(modes_2c),
        "v3_modes": dict(modes_v3),
        "cache_stats": rag_engine.cache_stats(),
        "tiers": tiers,
    }
    REPORT_JSON_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render Markdown Ablation Report
    tier_order = [
        ("V1_Legacy", "V1 旧版（pypdf + 400字硬切）"),
        ("V2a_BM25_Parent", "V2a（MinerU + 父子 + 缓存BM25）"),
        ("V2b_Hybrid_RRF", "V2b（+ 并发 Zilliz BGE-M3 + RRF）"),
        ("V2c_Full_Rerank", "V2c（+ Top-8 收敛 Rerank，无快车道）"),
        ("V3_Adaptive_Full", "V3 终版（+ 自适应快车道 + 并发 + 缓存）"),
    ]
    md = [
        "# 《充电桩运维新项目》RAG V1→V3 五档消融实验报告（50 标准回归 + 30 地狱级 Hard Set）",
        "",
        "## 一、真实线上底座与解析统计",
        f"- **数据库文档总数**：`{len(db_docs)}` 份 | **解析引擎分布**：`{json.dumps(dict(parser_dist), ensure_ascii=False)}`",
        f"- **Zilliz Cloud 向量库**：`{vec_status.get('collection')}`（`ok={vec_status.get('ok')}`, `row_count={vec_status.get('row_count')}`, `embedding={vec_status.get('embedding_model')}`）",
        f"- **V2c 实测模式分布**：`{json.dumps(dict(modes_2c), ensure_ascii=False)}`",
        f"- **V3 自适应路由分布**：`{json.dumps(dict(modes_v3), ensure_ascii=False)}`（快车道命中 `{len(fast_lats)}` 题 P50=`{tiers['V3_Adaptive_Full']['fast_path_p50_ms']}ms` | 慢车道 P50=`{tiers['V3_Adaptive_Full']['slow_path_p50_ms']}ms`）",
        "",
        "## 二、五档消融总览（Std50 回归集 vs Hard30 对抗集 vs 80题总计，全程 `use_cache=False` 真实冷查询实测）",
        "",
        "| 实验档位 | Std50 通过率 | **Hard30 通过率** | **80题总通过率** | 80题 Hit@1 | 80题 MRR | P50 / P95 (ms) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for key, label in tier_order:
        t = tiers[key]
        md.append(
            f"| {label} | {t['std50']['pass_pct']}% | **{t['hard30']['pass_pct']}%** | **{t['all80']['pass_pct']}%** | {t['all80']['hit1_pct']}% | {t['all80']['mrr']} | {t['p50_ms']} / {t['p95_ms']} |"
        )

    hard_groups = [
        ("colloquial_semantic", "Hard-1. 零专业词大白话口语题 (10题)"),
        ("multi_doc_hop", "Hard-2. 跨 2 篇文档多跳综合题 (8题)"),
        ("near_ood_trap", "Hard-3. 近邻库外新能源陷阱拒答题 (6题)"),
        ("legacy_bait_distractor", "Hard-4. 旧版钓鱼与易混干扰题 (6题)"),
    ]
    md += [
        "",
        "## 三、Hard Set 30 题分维度消融明细（最能体现每层组件的真实价值！）",
        "",
        "| Hard Set 维度 | V1 旧版 | V2a 缓存BM25 | V2b +Milvus向量 | V2c +Rerank | **V3 自适应终版** |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for gkey, glabel in hard_groups:
        vals = [f"{tiers[k]['by_group'].get(gkey, {}).get('pass_pct', 0)}%" for k, _ in tier_order]
        md.append(f"| {glabel} | {vals[0]} | {vals[1]} | {vals[2]} | {vals[3]} | **{vals[4]}** |")

    bad_cases = tiers["V3_Adaptive_Full"]["failed"]
    md += ["", f"## 四、V3 终版剩余 Bad Case 归因清单（共 {len(bad_cases)} 条）", ""]
    if not bad_cases:
        md.append("- 无未通过用例。")
    else:
        for bc in bad_cases:
            md.append(
                f"- `{bc['id']}` [{bc['group']}] {bc['query']} -> Top4={bc.get('top_doc_codes')} | missing_kw={bc.get('missing_keywords', [])} | missing_docs={bc.get('missing_docs', [])} | reranks={bc.get('top_reranks', [])}"
            )

    REPORT_MD_PATH.write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = asyncio.run(run_ablation())
    print("\n=== 80-Question 4-Tier Ablation Summary ===")
    print("Parsers:", rep["parser_distribution"])
    print("V3 modes:", rep["v3_modes"])
    for k, t in rep["tiers"].items():
        print(
            f"  {k:16s} | Std50={t['std50']['pass_pct']:5.1f}% | Hard30={t['hard30']['pass_pct']:5.1f}% | "
            f"All80={t['all80']['pass_pct']:5.1f}% | MRR={t['all80']['mrr']:.4f} | P50={t['p50_ms']:5.1f}ms | P95={t['p95_ms']:5.1f}ms | fail={len(t['failed'])}"
        )
    print(f"Report saved -> {REPORT_MD_PATH}")
