"""Unit & integration tests for Enterprise RAG 2.0 upgrades:
  - Structured PDF / Word (embedded tables) / Excel parsing
  - Parent-Child chunking + table header injection + section breadcrumbs
  - Independent BM25 + exact technical code recall + Parent back-fetch
  - Archived version isolation (v1.0 archived vs v2.0 active)
  - RBAC permission filtering (staff blocked vs admin allowed)
  - Out-of-domain refusal guard
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base
from app.core.security import CurrentUserContext, DATA_SCOPE_PERSONAL, DATA_SCOPE_PLATFORM
from app.models.entities import AIKnowledgeBase, AIKnowledgeIngestTask
from app.rag.chunker import build_parent_child_chunks
from app.rag.engine import prepare_document_index_fields, rag_engine
from app.rag.ingest_tasks import run_knowledge_ingest_task
from app.rag.parser import compute_content_hash, parse_document_structured

CORPUS_DIR = Path(__file__).resolve().parents[1] / "data" / "kb_corpus"


def test_docx_parser_extracts_embedded_tables():
    docx_path = CORPUS_DIR / "06_两票三制与高压带电作业安全SOP_v2.0.docx"
    parsed = parse_document_structured(docx_path.name, docx_path.read_bytes())
    assert parsed.parser_engine == "python_docx_structured"
    assert parsed.table_count >= 1
    assert "直流高压第一种工作票" in parsed.content_markdown
    assert "防电弧面罩" in parsed.content_markdown


def test_pdf_parser_extracts_tables_without_page_footer_noise():
    pdf_path = CORPUS_DIR / "02_GBT27930_BMS通信协议与故障码速查手册_v2.0.pdf"
    parsed = parse_document_structured(pdf_path.name, pdf_path.read_bytes())
    assert parsed.table_count >= 1
    assert "CEM-BRM" in parsed.content_markdown
    assert "TJA1042" in parsed.content_markdown
    assert "第 1 页" not in parsed.content_markdown


def test_parent_child_chunker_table_header_injection():
    xlsx_path = CORPUS_DIR / "09_直流桩与储能全量故障码处置台账_v2.0.xlsx"
    parsed = parse_document_structured(xlsx_path.name, xlsx_path.read_bytes())
    parents, children = build_parent_child_chunks(
        parsed.content_markdown,
        doc_title="故障码台账",
        table_parent_rows=5,
    )
    assert len(parents) >= 6
    assert len(children) >= 35
    # Every split table parent must preserve Markdown table header row!
    table_parents = [p for p in parents if p["chunk_type"] == "table"]
    assert all("故障码" in p["text"] and "| ---" in p["text"] for p in table_parents)
    # Every child must link to an existing parent_id
    parent_ids = {p["parent_id"] for p in parents}
    assert all(c["parent_id"] in parent_ids for c in children)


def test_rag_v2_version_rbac_exact_code_and_refusal():
    async def _run() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(bind=engine, expire_on_commit=False)

        test_files = [
            ("KB-RULE-OLD-001", "旧版排班制度", "运维制度", "08_运维排班与高危审批制度_v1.0_已归档.docx", "v1.0", "archived", ["ROLE_PLATFORM_ADMIN", "ROLE_FIELD_STAFF"]),
            ("KB-RULE-002", "现行排班制度", "运维制度", "12_运维排班与高危审批制度_v2.0_现行.md", "v2.0", "active", ["ROLE_PLATFORM_ADMIN", "ROLE_FIELD_STAFF"]),
            ("KB-ADMIN-001", "内部采购底价", "运维制度", "11_管理员专享_备件采购底价与外包结算考核标准_v2.0.xlsx", "v2.0", "active", ["ROLE_PLATFORM_ADMIN"]),
            ("KB-XLSX-001", "故障码台账", "故障案例库", "09_直流桩与储能全量故障码处置台账_v2.0.xlsx", "v2.0", "active", ["ROLE_PLATFORM_ADMIN", "ROLE_FIELD_STAFF"]),
        ]

        async with Session() as db:
            for code, title, cat, fname, ver, status, roles in test_files:
                raw = (CORPUS_DIR / fname).read_bytes()
                parsed = parse_document_structured(fname, raw)
                fields = prepare_document_index_fields(
                    title=title,
                    content_markdown=parsed.content_markdown,
                    filename=fname,
                    raw_bytes=raw,
                    parser_engine=parsed.parser_engine,
                )
                db.add(
                    AIKnowledgeBase(
                        id=str(uuid.uuid4()),
                        doc_code=code,
                        title=title,
                        category=cat,
                        file_type=parsed.file_type,
                        version=ver,
                        status=status,
                        allowed_roles=roles,
                        content_text=fields["content_text"],
                        summary=fields["summary"],
                        parent_chunks_json=fields["parent_chunks_json"],
                        chunks_json=fields["chunks_json"],
                        content_hash=fields["content_hash"],
                        parser_engine=fields["parser_engine"],
                    )
                )
            await db.commit()

            staff = CurrentUserContext(
                SimpleNamespace(id="u-staff", username="staff01", real_name="张伟", phone="", project_id=None, station_id=None, role_id=None, is_active=True),
                SimpleNamespace(role_code="ROLE_FIELD_STAFF", role_name="一线运维员", data_scope=DATA_SCOPE_PERSONAL),
                [],
            )
            admin = CurrentUserContext(
                SimpleNamespace(id="u-admin", username="admin", real_name="管理员", phone="", project_id=None, station_id=None, role_id=None, is_active=True),
                SimpleNamespace(role_code="ROLE_PLATFORM_ADMIN", role_name="平台管理员", data_scope=DATA_SCOPE_PLATFORM),
                ["*"],
            )

            # 1. Version isolation: archived v1.0 must NOT be returned
            ver_hits = await rag_engine.search(db, query="现行场站巡检周期和单人每日子任务上限是多少？", user=staff, top_k=3, use_rerank=False)
            assert ver_hits and ver_hits[0]["doc_code"] == "KB-RULE-002"
            assert all(h["doc_code"] != "KB-RULE-OLD-001" for h in ver_hits)

            # 2. RBAC deny for staff, allow for admin
            deny_hits = await rag_engine.search(db, query="40kW液冷充电功率模块年度集采协议底价多少元", user=staff, top_k=3, use_rerank=False)
            assert all(h["doc_code"] != "KB-ADMIN-001" for h in deny_hits)

            allow_hits = await rag_engine.search(db, query="40kW液冷充电功率模块年度集采协议底价多少元", user=admin, top_k=3, use_rerank=False)
            assert allow_hits and allow_hits[0]["doc_code"] == "KB-ADMIN-001"
            assert "4850" in allow_hits[0]["snippet"]

            # 3. Exact technical code recall + parent back-fetch
            code_hits = await rag_engine.search(db, query="报 PCS-F202 怎么办", user=staff, top_k=3, use_rerank=False)
            assert code_hits and code_hits[0]["doc_code"] == "KB-XLSX-001"
            assert "LCL" in code_hits[0]["snippet"]
            assert code_hits[0]["parent_id"]

            # 4. Out-of-domain refusal
            ood_hits = await rag_engine.search(db, query="红烧肉怎么炒糖色不发苦", user=staff, top_k=3, use_rerank=False)
            assert ood_hits == []

        await engine.dispose()

    asyncio.run(_run())


def test_rag_v3_bm25_cache_and_adaptive_routing():
    async def _run() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(bind=engine, expire_on_commit=False)

        rag_engine.invalidate_cache()
        async with Session() as db:
            raw = (CORPUS_DIR / "09_直流桩与储能全量故障码处置台账_v2.0.xlsx").read_bytes()
            parsed = parse_document_structured("09_直流桩与储能全量故障码处置台账_v2.0.xlsx", raw)
            fields = prepare_document_index_fields(
                title="故障码台账",
                content_markdown=parsed.content_markdown,
                filename="09_直流桩与储能全量故障码处置台账_v2.0.xlsx",
                raw_bytes=raw,
                parser_engine=parsed.parser_engine,
            )
            db.add(
                AIKnowledgeBase(
                    id=str(uuid.uuid4()),
                    doc_code="KB-XLSX-001",
                    title="故障码台账",
                    category="故障案例库",
                    file_type=parsed.file_type,
                    version="v2.0",
                    status="active",
                    allowed_roles=["ROLE_PLATFORM_ADMIN", "ROLE_FIELD_STAFF"],
                    content_text=fields["content_text"],
                    summary=fields["summary"],
                    parent_chunks_json=fields["parent_chunks_json"],
                    chunks_json=fields["chunks_json"],
                    content_hash=fields["content_hash"],
                    parser_engine=fields["parser_engine"],
                )
            )
            await db.commit()

            staff = CurrentUserContext(
                SimpleNamespace(id="u-staff", username="staff01", real_name="张伟", phone="", project_id=None, station_id=None, role_id=None, is_active=True),
                SimpleNamespace(role_code="ROLE_FIELD_STAFF", role_name="一线运维员", data_scope=DATA_SCOPE_PERSONAL),
                [],
            )

            before_stats = rag_engine.cache_stats()

            # 1. Exact single-hop fault code -> Adaptive Fast Path + warms BM25 snapshot cache
            fast_hits = await rag_engine.search(
                db, query="报 PCS-F202 怎么办", user=staff, top_k=3, use_rerank=True, adaptive_routing=True, use_cache=False
            )
            assert fast_hits and fast_hits[0]["doc_code"] == "KB-XLSX-001"
            assert fast_hits[0]["routing_path"] == "fast_exact_code"
            assert fast_hits[0]["retrieval_mode"] == "adaptive_fast_exact_code"

            mid_stats = rag_engine.cache_stats()
            assert mid_stats["bm25_cache_misses"] == before_stats["bm25_cache_misses"] + 1
            assert mid_stats["adaptive_fast_path_hits"] == before_stats["adaptive_fast_path_hits"] + 1

            # 2. Second query on same corpus -> BM25 cache HIT (no rebuild)
            second_hits = await rag_engine.search(
                db, query="直流桩报 DC-E104 如何排查", user=staff, top_k=3, use_rerank=True, adaptive_routing=True, use_cache=False
            )
            assert second_hits and second_hits[0]["routing_path"] == "fast_exact_code"
            after_stats = rag_engine.cache_stats()
            assert after_stats["bm25_cache_hits"] == mid_stats["bm25_cache_hits"] + 1

            # 3. Cross-doc multi-hop query with fault code + spare part intent -> MUST stay on Slow Path
            assert rag_engine._extract_fast_path_codes("报 DC-E104 怎么排查，需要换什么备件？") == []
            # 4. Colloquial query without code -> MUST stay on Slow Path
            assert rag_engine._extract_fast_path_codes("大电池柜子冒黑烟了能不能撬门喷灭火器") == []

            # 5. Cache invalidation bumps version and clears snapshots
            prev_ver = after_stats["cache_version"]
            rag_engine.invalidate_cache()
            cleared_stats = rag_engine.cache_stats()
            assert cleared_stats["cache_version"] == prev_ver + 1
            assert cleared_stats["bm25_cached_snapshots"] == 0

        await engine.dispose()

    asyncio.run(_run())


def test_rag_v3_async_ingest_task_state_machine():
    async def _run() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(bind=engine, expire_on_commit=False)

        sample_md = "# 液冷桩紧急泄压 SOP\n\n## 1. 泄压阈值\n当冷却管路压力超过 0.35MPa 时立即触发自动泄压阀并停机检查。\n".encode("utf-8")
        c_hash = compute_content_hash(sample_md)

        async with Session() as db:
            task1 = AIKnowledgeIngestTask(
                filename="liquid_relief_sop.md",
                title="液冷桩紧急泄压 SOP",
                category="SOP知识库",
                dept_scope="all",
                file_url="/uploads/knowledge/liquid_relief_sop.md",
                content_hash=c_hash,
                status="queued",
                progress=5,
                stage_message="已入队",
            )
            db.add(task1)
            await db.commit()
            await db.refresh(task1)
            t1_id = task1.id

        # Run worker: queued -> parsing -> chunking -> indexing -> active
        from app.rag import vector_store as _vs
        orig_enabled = _vs.is_enabled
        _vs.is_enabled = lambda: False  # type: ignore[assignment]
        uploader_id = str(uuid.uuid4())
        try:
            res1 = await run_knowledge_ingest_task(
                t1_id,
                raw_bytes=sample_md,
                filename="liquid_relief_sop.md",
                doc_title="液冷桩紧急泄压 SOP",
                category="SOP知识库",
                dept_scope="all",
                file_url="/uploads/knowledge/liquid_relief_sop.md",
                uploaded_by=uploader_id,
                session_factory=Session,
            )
            assert res1["status"] == "active"
            assert res1["progress"] == 100
            assert res1["doc_id"] and res1["doc_code"]
            assert res1["parent_chunk_count"] >= 1
            assert res1["chunk_count"] >= 1

            # Second identical upload -> idempotent SHA-256 deduplicated
            async with Session() as db:
                task2 = AIKnowledgeIngestTask(
                    filename="liquid_relief_sop_copy.md",
                    title="液冷桩紧急泄压 SOP 副本",
                    category="SOP知识库",
                    dept_scope="all",
                    file_url="/uploads/knowledge/liquid_relief_sop_copy.md",
                    content_hash=c_hash,
                    status="queued",
                    progress=5,
                    stage_message="已入队",
                )
                db.add(task2)
                await db.commit()
                await db.refresh(task2)
                t2_id = task2.id

            res2 = await run_knowledge_ingest_task(
                t2_id,
                raw_bytes=sample_md,
                filename="liquid_relief_sop_copy.md",
                doc_title="液冷桩紧急泄压 SOP 副本",
                category="SOP知识库",
                dept_scope="all",
                file_url="/uploads/knowledge/liquid_relief_sop_copy.md",
                uploaded_by=uploader_id,
                session_factory=Session,
            )
            assert res2["status"] == "deduplicated"
            assert res2["progress"] == 100
            assert res2["doc_id"] == res1["doc_id"]
        finally:
            _vs.is_enabled = orig_enabled

        await engine.dispose()

    asyncio.run(_run())


def test_rag_v3_batch_concurrent_ingest_and_dedup(tmp_path):
    """Verify multiple documents execute concurrently through bounded Worker pool with zero lock conflicts."""
    import uuid
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.core.database import Base
    from app.models.entities import AIKnowledgeIngestTask
    from app.rag.engine import compute_content_hash
    from app.rag.ingest_tasks import dispatch_knowledge_ingest_task, get_ingest_pool_stats, register_task_meta
    from app.rag import vector_store as _vs

    async def _run():
        db_url = f"sqlite+aiosqlite:///{tmp_path / 'batch_async.db'}"
        engine = create_async_engine(db_url, echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        orig_enabled = _vs.is_enabled
        _vs.is_enabled = lambda: False
        try:
            uploader_id = str(uuid.uuid4())
            batch_id = "BATCH-TEST01"
            docs_payload = [
                ("doc1.md", "# LC-E301 液冷流量低排查\n\n检查循环泵转速与冷却液液位。"),
                ("doc2.md", "# PCS-F404 直流母线过压\n\n封锁 PWM 脉冲并核查直流电容均压电阻。"),
                ("doc3.md", "# SOP-PM-2026 季度巡检\n\nA类枢纽站每7天巡检一次，绝缘红线 >=10MΩ。"),
            ]
            task_objs = []
            async with Session() as db:
                for fname, text in docs_payload:
                    raw = text.encode("utf-8")
                    t = AIKnowledgeIngestTask(
                        filename=fname,
                        title=fname,
                        category="设备手册",
                        dept_scope="all",
                        file_url=f"/uploads/knowledge/{fname}",
                        content_hash=compute_content_hash(raw),
                        status="queued",
                        progress=5,
                        stage_message="queued",
                    )
                    db.add(t)
                    task_objs.append((t, raw, fname))
                await db.commit()
                for t, _, _ in task_objs:
                    await db.refresh(t)
                    register_task_meta(t.id, batch_id=batch_id, file_size_kb=1.2)

            coros = [
                dispatch_knowledge_ingest_task(
                    t.id,
                    raw_bytes=raw,
                    filename=fname,
                    doc_title=fname,
                    category="设备手册",
                    dept_scope="all",
                    file_url=f"/uploads/knowledge/{fname}",
                    uploaded_by=uploader_id,
                    session_factory=Session,
                )
                for t, raw, fname in task_objs
            ]
            results = await asyncio.gather(*coros)
            assert len(results) == 3
            assert all(r["status"] == "active" and r["progress"] == 100 for r in results)
            assert all(r["batch_id"] == batch_id and r["worker_slot"] for r in results)
            assert len({r["doc_code"] for r in results}) == 3
            stats = get_ingest_pool_stats()
            assert stats["active_workers"] == 0
            assert stats["max_concurrency"] >= 1
        finally:
            _vs.is_enabled = orig_enabled

        await engine.dispose()

    asyncio.run(_run())


def test_copilot_sliding_window_and_context_compression(tmp_path):
    """Verify multi-turn sliding window (6 msgs) + rolling summary context compression triggers & persists."""
    import uuid
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.core.database import Base
    from app.models.entities import AIChatMessage, AIChatSession
    from app.agents.copilot_agent import OpsCopilotAgent

    async def _run():
        db_url = f"sqlite+aiosqlite:///{tmp_path / 'copilot_mem.db'}"
        engine = create_async_engine(db_url, echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        agent = OpsCopilotAgent()
        async with Session() as db:
            sess = AIChatSession(user_id=str(uuid.uuid4()), title="多轮上下文压缩测试", channel="admin")
            db.add(sess)
            await db.flush()
            turns = [
                ("张江站 DC-E104 绝缘报警怎么处理？", "根据《GB/T 18487.1》，母线绝缘低于 100Ω/V 需立即急停断电并排查枪头受潮。"),
                ("12位师傅里谁现在最空闲？", "当前孙涛、陈刚在手 0 单最空闲，可优先派往张江站消缺。"),
                ("上海今天高温多少度，需要发特巡吗？", "上海实时气温 37℃，已触发 35℃ 高温特巡阈值，建议立即派发液冷散热特巡。"),
            ]
            for uq, aa in turns:
                db.add(AIChatMessage(session_id=sess.id, role="user", content=uq))
                db.add(AIChatMessage(session_id=sess.id, role="assistant", content=aa))
            await db.commit()

            all_msgs = [
                AIChatMessage(session_id=sess.id, role=r, content=c)
                for uq, aa in turns
                for (r, c) in (("user", uq), ("assistant", aa))
            ]
            from app.agents import llm_client as _lc
            orig_chat = _lc.llm_gateway.chat_with_tools
            async def _fake_none(*args, **kwargs):
                return None
            _lc.llm_gateway.chat_with_tools = _fake_none
            try:
                win, summary, comp_cnt, raw_chars = await agent._compress_overflow_memory(sess, all_msgs)
            finally:
                _lc.llm_gateway.chat_with_tools = orig_chat

            assert len(win) == 4
            assert comp_cnt == 2
            assert "DC-E104" in summary and len(summary) > 10
            assert raw_chars > 20
            state = agent.build_memory_state(
                total_messages=8,
                compressed_messages=comp_cnt,
                memory_summary=summary,
                raw_overflow_chars=raw_chars,
            )
            assert state["compression_active"] is True
            assert state["active_window_messages"] == 6
            assert state["window_size"] == 6
            assert state["compressed_messages"] == 2
            assert state["memory_summary"] == summary

        await engine.dispose()

    asyncio.run(_run())
