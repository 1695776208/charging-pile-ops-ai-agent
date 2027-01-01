from __future__ import annotations

import json
from datetime import date, datetime
import time
import uuid
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm_client import clean_plain_text, llm_gateway
from app.agents.multi_agents import (
    fault_diagnosis_agent,
    inspection_report_agent,
    maintenance_suggest_agent,
    report_orchestrator_agent,
    risk_control_agent,
    work_order_scheduling_agent,
)
from app.agents.workflow import workflow_runner
from app.core.database import get_db
from app.core.observability import record_operation_log
from app.core.security import (
    CurrentUserContext,
    DATA_SCOPE_PROJECT,
    DATA_SCOPE_STATION,
    get_current_user,
    require_dispatcher,
    require_platform_admin,
)
from app.core.storage import storage_service
from app.core.ws_manager import ws_manager
from app.mcp_server.ops_mcp import ops_mcp_server
from app.models.entities import (
    AIAgentTask,
    AIAgentTrace,
    AIFeedback,
    AIKnowledgeBase,
    AIKnowledgeIngestTask,
    AIPromptTemplate,
    AIReport,
)
from app.rag.engine import (
    chunk_text,
    compute_content_hash,
    parse_document_bytes,
    parse_document_structured,
    prepare_document_index_fields,
    rag_engine,
    summarize_long_text,
)
from app.rag.ingest_tasks import (
    dispatch_knowledge_ingest_task,
    get_ingest_pool_stats,
    get_task_batch_id,
    register_task_meta,
    run_knowledge_ingest_task,
    serialize_ingest_task,
)
from app.schemas.domain import (
    AIAssistantAskRequest,
    AIFaultDiagnoseRequest,
    AIFeedbackRequest,
    AIInspectionReportRequest,
    AIMaintenanceSuggestRequest,
    AIReportGenerateRequest,
    AIRiskCheckRequest,
    AIWorkOrderGenerateRequest,
    ConfirmAgentTaskRequest,
    CreateAgentTaskRequest,
    KnowledgeCreateRequest,
    ReplanAgentTaskRequest,
)
from app.services.notification_service import notification_service
from app.services.work_order_service import get_active_rule_version

router = APIRouter(tags=["AI Agent 中心、运维分析报告与 RAG 知识库"])


# ============================================================
# 5.3 核心单点 AI Agent 接口
# ============================================================
@router.post("/ai/work-order/generate")
async def ai_generate_work_order_plans(
    req: AIWorkOrderGenerateRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    eff_project_id = req.project_id
    eff_station_ids = list(req.station_ids or [])
    if current_user.data_scope == DATA_SCOPE_STATION and current_user.station_id:
        eff_project_id = current_user.project_id
        eff_station_ids = [current_user.station_id]
    elif current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        eff_project_id = current_user.project_id
    res = await work_order_scheduling_agent.generate_plans(
        db,
        project_id=eff_project_id,
        station_ids=eff_station_ids,
        order_type=req.order_type,
        inspect_frequency=req.inspect_frequency,
        inspect_cycle_count=req.inspect_cycle_count,
        inspect_count=req.inspect_count,
    )
    await record_operation_log(
        db,
        log_type="ai_audit",
        module="ai_work_order",
        action="AI 智能工单多方案生成",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        detail={"order_type": req.order_type, "feasible": res["feasible"]},
    )
    await db.commit()
    return res


@router.post("/ai/fault/diagnose")
async def ai_diagnose_fault(
    req: AIFaultDiagnoseRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await fault_diagnosis_agent.diagnose(
        db,
        description=req.description,
        fault_id=req.fault_id,
        station_id=req.station_id,
        pile_asset_code=req.pile_asset_code,
        fault_level=req.fault_level or "一般",
        user=current_user,
    )
    await db.commit()
    return res


@router.post("/ai/inspection/report")
async def ai_generate_inspection_report(
    req: AIInspectionReportRequest,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await inspection_report_agent.generate_inspection_report(
        db,
        record_id=req.record_id,
        subtask_id=req.subtask_id,
        work_order_id=req.work_order_id,
        images=req.images,
        raw_notes=req.raw_notes or "",
    )


@router.post("/ai/maintenance/suggest")
async def ai_maintenance_suggest(
    req: AIMaintenanceSuggestRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await maintenance_suggest_agent.suggest(
        db,
        station_id=req.station_id,
        diagnosis_summary=req.diagnosis_summary or "",
        context=req.context or "",
        user=current_user,
    )


@router.post("/ai/report/generate")
async def ai_generate_ops_report(
    req: AIReportGenerateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await report_orchestrator_agent.generate_and_save_report(
        db,
        report_type=req.report_type,
        project_id=req.project_id,
        station_id=req.station_id,
        period_start=req.period_start,
        period_end=req.period_end,
        push_channels=req.push_channels,
        title=req.title,
        created_by=current_user.id,
    )


@router.get("/ai/reports")
async def list_ai_reports(
    report_type: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AIReport).order_by(desc(AIReport.created_at))
    if report_type:
        stmt = stmt.where(AIReport.report_type == report_type)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "report_no": r.report_no,
                "title": r.title,
                "report_type": r.report_type,
                "period_start": str(r.period_start),
                "period_end": str(r.period_end),
                "content": r.content,
                "markdown_text": r.markdown_text,
                "file_url": r.file_url,
                "push_channels": r.push_channels or [],
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/ai/reports/compare")
async def compare_ai_reports(
    report_a_id: str = Query(...),
    report_b_id: str = Query(...),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.12: 运维分析报告历史对比能力。"""
    ra = (await db.execute(select(AIReport).where(AIReport.id == report_a_id))).scalar_one_or_none()
    rb = (await db.execute(select(AIReport).where(AIReport.id == report_b_id))).scalar_one_or_none()
    if not ra or not rb:
        raise HTTPException(status_code=404, detail="待对比的历史报告不存在")

    ka = (ra.content or {}).get("overview", {}).get("kpis", {})
    kb = (rb.content or {}).get("overview", {}).get("kpis", {})
    ha = (ra.content or {}).get("device_diagnosis", {}).get("health_score", 90)
    hb = (rb.content or {}).get("device_diagnosis", {}).get("health_score", 90)
    ea = (ra.content or {}).get("charge_discharge", {}).get("efficiency_pct", 89.0)
    eb = (rb.content or {}).get("charge_discharge", {}).get("efficiency_pct", 89.0)

    def _diff(x, y):
        return round(float(y or 0) - float(x or 0), 2)

    return {
        "baseline": {"id": ra.id, "report_no": ra.report_no, "title": ra.title, "period": f"{ra.period_start}~{ra.period_end}"},
        "target": {"id": rb.id, "report_no": rb.report_no, "title": rb.title, "period": f"{rb.period_start}~{rb.period_end}"},
        "deltas": {
            "total_orders_delta": _diff(ka.get("total_orders"), kb.get("total_orders")),
            "completion_rate_delta_pct": _diff(ka.get("completion_rate"), kb.get("completion_rate")),
            "overdue_rate_delta_pct": _diff(ka.get("overdue_rate"), kb.get("overdue_rate")),
            "online_rate_delta_pct": _diff(ka.get("online_rate"), kb.get("online_rate")),
            "health_score_delta": _diff(ha, hb),
            "efficiency_delta_pct": _diff(ea, eb),
            "anomaly_count_delta": len((rb.content or {}).get("anomalies", [])) - len((ra.content or {}).get("anomalies", [])),
        },
        "conclusion": (
            f"与基线报告 {ra.report_no} 相比，目标报告 {rb.report_no} 的设备健康度变化 {_diff(ha, hb):+.1f} 分，"
            f"工单逾期率变化 {_diff(ka.get('overdue_rate'), kb.get('overdue_rate')):+.1f}%，"
            f"充放电效率变化 {_diff(ea, eb):+.1f}%。"
        ),
    }


@router.post("/ai/reports/{report_id}/push")
async def push_existing_report(
    report_id: str,
    channels: list[str] = Query(default=["feishu", "email", "in_app"]),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rep = (await db.execute(select(AIReport).where(AIReport.id == report_id))).scalar_one_or_none()
    if not rep:
        raise HTTPException(status_code=404, detail="报告不存在")
    res = await notification_service.send(
        db,
        channels=channels,
        title=f"【运维报告推送】{rep.title}",
        content=(rep.markdown_text or "")[:1200],
        recipient_user_id=current_user.id,
        detail_payload={"report_id": rep.id, "report_no": rep.report_no},
    )
    await db.commit()
    return {"report_id": rep.id, "push_results": res}


@router.post("/ai/assistant/ask")
async def ai_assistant_ask(
    req: AIAssistantAskRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.12 & 5.3: 学习助手追问与报告下钻分析（结合 RAG 知识库与报告上下文）."""
    report_context = ""
    if req.report_id:
        rep = (await db.execute(select(AIReport).where(AIReport.id == req.report_id))).scalar_one_or_none()
        if rep:
            report_context = f"当前追问报告：《{rep.title}》\n核心内容：{rep.markdown_text[:1200]}"

    rag_hits = await rag_engine.search(db, query=req.question, user=current_user, category=req.category, top_k=3)
    mcp_energy = await ops_mcp_server.call_tool(db, "get_energy_storage_realtime", {"station_id": req.station_id})

    top_ref = rag_hits[0] if rag_hits else None
    if not rag_hits and not report_context:
        return {
            "question": req.question,
            "answer": "当前问题超出本平台自有光储充国标运维知识库范围（或当前账号无权限查看），系统已触发 RAG V3 安全拒答，防止模型编造错误处置步骤。请核实问题或联系管理员。",
            "references": [],
            "retrieval_mode": "empty_refusal",
            "realtime_snapshot": mcp_energy,
            "model_used": "rag-v3-refusal-guard",
        }

    rag_context = "\n\n".join(
        f"【出处：《{h['title']}》 {h.get('version', '')} | {h.get('section_path', '')}】\n{h['snippet'][:750]}"
        for h in rag_hits
    ) or "无直接命中知识库片段"
    fallback = (
        f"【AI 运维助手回答】针对您的问题「{req.question}」：\n"
        + (f"1. 知识库依据（《{top_ref['title']}》）：{top_ref['snippet'][:240]}\n" if top_ref else "")
        + (f"2. 报告下钻上下文：已结合所选运维报告指标进行交叉核验。\n" if report_context else "")
        + f"3. 实时运行参考：当前监测站点 SOC {mcp_energy['soc_pct']}%、SOH {mcp_energy['soh_pct']}%、电芯最高温 {mcp_energy['cell_max_temp_c']}℃。\n"
        + "4. 建议动作：如需将上述分析转化为工单，可在 AI Agent 中心一键启动智能调度工作流并人工确认下发。"
    )
    llm_res = await llm_gateway.generate(
        system_prompt="你是充电桩与储能电站运维专家助手。请严格依据下方知识库父块原文和报告内容，用清晰简洁的纯中文分点作答并标明引用文档《标题》，禁止编造库外数值，禁止使用#、*、|、---等任何Markdown符号。",
        user_prompt=f"问题：{req.question}\n{report_context}\n\n企业知识库检索原文：\n{rag_context}\n\n实时运行参考：SOC {mcp_energy['soc_pct']}%，SOH {mcp_energy['soh_pct']}%",
        fallback_text=fallback,
        agent_name="assistant",
    )
    return {
        "question": req.question,
        "answer": clean_plain_text(llm_res["text"], max_len=800),
        "references": rag_hits,
        "retrieval_mode": top_ref["retrieval_mode"] if top_ref else "report_only",
        "realtime_snapshot": mcp_energy,
        "model_used": llm_res["model"],
    }


@router.post("/ai/risk/check")
async def ai_risk_check(
    req: AIRiskCheckRequest,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await risk_control_agent.check_risks(
        db,
        work_order_id=req.work_order_id,
        fault_id=req.fault_id,
        record_id=req.record_id,
        scope=req.scope,
    )


# ============================================================
# 5.3 & 5.5 LangGraph Agent 任务生命周期接口
# ============================================================
@router.get("/ai/agent/tasks")
async def list_agent_tasks(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(AIAgentTask).order_by(desc(AIAgentTask.created_at)).limit(50))).scalars().all()
    return {
        "items": [
            {
                "id": t.id,
                "task_type": t.task_type,
                "schedule_date": t.schedule_date,
                "time_window": t.time_window,
                "status": t.status,
                "current_node": t.current_node,
                "progress": t.progress,
                "rule_version": t.rule_version,
                "replan_count": t.replan_count,
                "scored_plans_count": len(t.scored_plans or []),
                "dispatch_result": t.dispatch_result,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in rows
        ]
    }


@router.post("/ai/agent/tasks")
async def create_agent_task(
    req: CreateAgentTaskRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """Section 5.5: POST /api/v1/ai/agent/tasks (严格按当前角色权限锁定项目与站点范围)"""
    eff_project_id = req.project_id
    eff_station_id = req.station_id
    eff_station_ids = list(req.station_ids or [])

    if current_user.data_scope == DATA_SCOPE_STATION and current_user.station_id:
        eff_project_id = current_user.project_id
        eff_station_id = current_user.station_id
        eff_station_ids = [current_user.station_id]
    elif current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        eff_project_id = current_user.project_id

    payload = req.model_dump()
    payload["project_id"] = eff_project_id
    payload["station_id"] = eff_station_id
    payload["station_ids"] = eff_station_ids

    rule_ver = await get_active_rule_version(db)
    task = AIAgentTask(
        task_type=req.task_type,
        tenant_id=req.tenant_id,
        project_id=eff_project_id,
        station_id=eff_station_id,
        schedule_date=req.schedule_date or str(date.today()),
        time_window=req.time_window,
        status="created",
        current_node="created",
        progress=0,
        rule_version=rule_ver,
        input_payload=payload,
        created_by=current_user.id,
    )
    db.add(task)
    await record_operation_log(
        db,
        log_type="operation",
        module="ai_agent_task",
        action=f"发起智能排班任务 ({req.order_type})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=task.id,
        detail={"rule_version": rule_ver, "project_id": eff_project_id, "station_ids": eff_station_ids},
    )
    await db.commit()
    return {"task_id": task.id, "status": task.status, "rule_version": rule_ver}


@router.post("/ai/schedule/one-click")
async def one_click_generate_three_plans(
    req: CreateAgentTaskRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """极简一键入口：一次请求直接生成 3 套建议工单方案 + 拟派单明细表 + 可手动换人的员工名单。"""
    created = await create_agent_task(req, current_user, db)
    task_id = created["task_id"]
    await workflow_runner.start_workflow(task_id)
    db.expire_all()
    return await get_agent_task_status(task_id, current_user, db)


@router.post("/ai/agent/tasks/{task_id}/start")
async def start_agent_task(
    task_id: str,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False, description="测试或实时演示可传 sync=true 同步执行至中断点"),
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """Section 5.5: POST /api/v1/ai/agent/tasks/{task_id}/start"""
    task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    await record_operation_log(
        db,
        log_type="operation",
        module="ai_agent_task",
        action="启动 LangGraph 工作流",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=task_id,
    )
    await db.commit()

    if sync:
        await workflow_runner.start_workflow(task_id)
        db.expire_all()
        return await get_agent_task_status(task_id, current_user, db)

    background_tasks.add_task(workflow_runner.start_workflow, task_id)
    return {"task_id": task_id, "status": "started"}


@router.get("/ai/agent/tasks/{task_id}")
async def get_agent_task_status(
    task_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 5.3: GET /api/v1/ai/agent/tasks/{id}"""
    task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    traces = (
        await db.execute(select(AIAgentTrace).where(AIAgentTrace.task_id == task_id).order_by(AIAgentTrace.created_at))
    ).scalars().all()
    return {
        "task_id": task.id,
        "task_type": task.task_type,
        "status": task.status,
        "current_node": task.current_node,
        "progress": task.progress,
        "rule_version": task.rule_version,
        "replan_count": task.replan_count,
        "schedule_date": task.schedule_date,
        "time_window": task.time_window,
        "candidate_plans": task.candidate_plans or [],
        "scored_plans": task.scored_plans or [],
        "selected_plan": task.selected_plan,
        "plan_explanation": task.plan_explanation,
        "confirmation": task.confirmation,
        "dispatch_result": task.dispatch_result,
        "report_text": task.report_text,
        "ws_events": ws_manager.get_history(task_id),
        "traces": [
            {
                "id": tr.id,
                "node_name": tr.node_name,
                "agent_name": tr.agent_name,
                "status": tr.status,
                "duration_ms": tr.duration_ms,
                "model_name": tr.model_name,
                "prompt_tokens": tr.prompt_tokens,
                "completion_tokens": tr.completion_tokens,
                "error_msg": tr.error_msg,
                "output_summary": tr.output_summary,
                "created_at": tr.created_at.isoformat() if tr.created_at else None,
            }
            for tr in traces
        ],
    }


@router.post("/ai/agent/tasks/{task_id}/confirm")
async def confirm_agent_task(
    task_id: str,
    req: ConfirmAgentTaskRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """Section 4.8 & 5.3 & 5.5: POST /api/v1/ai/agent/tasks/{task_id}/confirm — 恢复 LangGraph interrupt 并执行下发。"""
    task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    await record_operation_log(
        db,
        log_type="operation",
        module="ai_agent_task",
        action=f"人工确认方案 {req.plan_id} (approved={req.approved})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=task_id,
        detail=req.model_dump(),
    )
    await db.commit()

    await workflow_runner.confirm_workflow(task_id, req.model_dump())
    db.expire_all()
    updated = await get_agent_task_status(task_id, current_user, db)
    return {"status": "resumed", "task": updated}


@router.post("/ai/agent/tasks/{task_id}/replan")
async def replan_agent_task(
    task_id: str,
    req: ReplanAgentTaskRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """Section 4.9 & 5.3: POST /api/v1/ai/agent/tasks/{task_id}/replan — 触发异常重排状态机。"""
    task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    await record_operation_log(
        db,
        log_type="operation",
        module="ai_agent_task",
        action=f"触发异常重排 ({req.event_type})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=task_id,
        detail=req.model_dump(),
    )
    await db.commit()

    await workflow_runner.trigger_replan(task_id, req.model_dump())
    db.expire_all()
    updated = await get_agent_task_status(task_id, current_user, db)
    return {"status": "replanned", "task": updated}


# ============================================================
# 5.4 WebSocket 进度推送
# ============================================================
@router.websocket("/ws/agent/tasks/{task_id}")
async def agent_task_progress_ws(websocket: WebSocket, task_id: str):
    await ws_manager.connect(task_id, websocket)
    try:
        while True:
            # Keep connection alive and echo ping
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"type": "pong", "task_id": task_id})
    except WebSocketDisconnect:
        ws_manager.disconnect(task_id, websocket)


# ============================================================
# 4.7 RAG 知识库、MCP 工具与反馈评估接口
# ============================================================
@router.get("/ai/knowledge")
async def list_knowledge_docs(
    category: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AIKnowledgeBase).order_by(desc(AIKnowledgeBase.created_at))
    if category:
        stmt = stmt.where(AIKnowledgeBase.category == category)
    rows = (await db.execute(stmt)).scalars().all()
    items = []
    for d in rows:
        doc_status = getattr(d, "status", "active") or "active"
        if current_user.data_scope != "platform" and doc_status != "active":
            continue
        if current_user.data_scope != "platform" and d.allowed_roles and current_user.role_code not in d.allowed_roles:
            continue
        if keyword:
            kw = keyword.strip().lower()
            if kw not in d.title.lower() and kw not in d.content_text.lower() and kw not in d.category.lower():
                continue
        items.append(
            {
                "id": d.id,
                "doc_code": d.doc_code,
                "title": d.title,
                "category": d.category,
                "file_type": d.file_type,
                "summary": d.summary,
                "chunk_count": len(d.chunks_json or []),
                "parent_chunk_count": len(getattr(d, "parent_chunks_json", None) or []),
                "parser_engine": getattr(d, "parser_engine", "native_markdown") or "native_markdown",
                "status": getattr(d, "status", "active") or "active",
                "dept_scope": d.dept_scope,
                "allowed_roles": d.allowed_roles or [],
                "version": d.version,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/ai/knowledge")
async def create_knowledge_doc(
    req: KnowledgeCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fields = prepare_document_index_fields(
        title=req.title,
        content_markdown=req.content_text,
        parser_engine="native_markdown",
    )
    dup = (
        await db.execute(
            select(AIKnowledgeBase).where(
                AIKnowledgeBase.content_hash == fields["content_hash"],
                AIKnowledgeBase.status == "active",
            )
        )
    ).scalar_one_or_none()
    if dup:
        return {
            "id": dup.id,
            "doc_code": dup.doc_code,
            "title": dup.title,
            "summary": dup.summary,
            "chunk_count": len(dup.chunks_json or []),
            "parent_chunk_count": len(getattr(dup, "parent_chunks_json", None) or []),
            "deduplicated": True,
            "vector_synced": False,
        }

    cnt = (await db.execute(select(func.count(AIKnowledgeBase.id)))).scalar() or 0
    doc = AIKnowledgeBase(
        doc_code=f"KB-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:03d}",
        title=req.title,
        category=req.category,
        file_type="md",
        content_text=fields["content_text"],
        summary=fields["summary"],
        chunks_json=fields["chunks_json"],
        parent_chunks_json=fields["parent_chunks_json"],
        content_hash=fields["content_hash"],
        parser_engine=fields["parser_engine"],
        status="active",
        dept_scope=req.dept_scope,
        project_id=req.project_id,
        allowed_roles=req.allowed_roles or ["ROLE_PLATFORM_ADMIN", "ROLE_PROJECT_ADMIN", "ROLE_STATION_ADMIN", "ROLE_FIELD_STAFF"],
        uploaded_by=current_user.id,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    vector_synced = await rag_engine.sync_doc(doc)
    return {
        "id": doc.id,
        "doc_code": doc.doc_code,
        "title": doc.title,
        "summary": doc.summary,
        "chunk_count": len(doc.chunks_json),
        "parent_chunk_count": len(doc.parent_chunks_json or []),
        "parser_engine": doc.parser_engine,
        "deduplicated": False,
        "vector_synced": vector_synced,
    }


@router.post("/ai/knowledge/upload")
async def upload_knowledge_file(
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    category: str = Form(default="设备手册"),
    dept_scope: str = Form(default="all"),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Enterprise RAG 2.0 多格式文档上传解析 (MinerU Cloud v4 / pdfplumber表格 / Word表格 / Excel表头注入)."""
    raw = await file.read()
    fname = file.filename or "document.txt"
    _, file_url = await storage_service.save_bytes(raw, fname, category="knowledge")
    parsed = parse_document_structured(fname, raw)
    doc_title = title or fname
    fields = prepare_document_index_fields(
        title=doc_title,
        content_markdown=parsed.content_markdown,
        filename=fname,
        raw_bytes=raw,
        parser_engine=parsed.parser_engine,
    )

    dup = (
        await db.execute(
            select(AIKnowledgeBase).where(
                AIKnowledgeBase.content_hash == fields["content_hash"],
                AIKnowledgeBase.status == "active",
            )
        )
    ).scalar_one_or_none()
    if dup:
        return {
            "id": dup.id,
            "doc_code": dup.doc_code,
            "title": dup.title,
            "file_type": dup.file_type,
            "parser_engine": dup.parser_engine,
            "summary": dup.summary,
            "chunk_count": len(dup.chunks_json or []),
            "parent_chunk_count": len(getattr(dup, "parent_chunks_json", None) or []),
            "table_count": parsed.table_count,
            "deduplicated": True,
            "vector_synced": False,
            "extracted_preview": dup.content_text[:300],
        }

    cnt = (await db.execute(select(func.count(AIKnowledgeBase.id)))).scalar() or 0
    doc = AIKnowledgeBase(
        doc_code=f"KB-UP-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:03d}",
        title=doc_title,
        category=category,
        file_type=parsed.file_type,
        file_url=file_url,
        content_text=fields["content_text"],
        summary=fields["summary"],
        chunks_json=fields["chunks_json"],
        parent_chunks_json=fields["parent_chunks_json"],
        content_hash=fields["content_hash"],
        parser_engine=fields["parser_engine"],
        status="active",
        dept_scope=dept_scope,
        allowed_roles=["ROLE_PLATFORM_ADMIN", "ROLE_PROJECT_ADMIN", "ROLE_STATION_ADMIN", "ROLE_FIELD_STAFF"],
        uploaded_by=current_user.id,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    vector_synced = await rag_engine.sync_doc(doc)
    return {
        "id": doc.id,
        "doc_code": doc.doc_code,
        "title": doc.title,
        "file_type": doc.file_type,
        "parser_engine": doc.parser_engine,
        "summary": doc.summary,
        "chunk_count": len(doc.chunks_json),
        "parent_chunk_count": len(doc.parent_chunks_json or []),
        "table_count": parsed.table_count,
        "deduplicated": False,
        "vector_synced": vector_synced,
        "extracted_preview": parsed.content_markdown[:300],
    }


@router.post("/ai/knowledge/upload-async", status_code=202)
async def upload_knowledge_file_async(
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    category: str = Form(default="设备手册"),
    dept_scope: str = Form(default="all"),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """异步文档上传接口（20ms 级秒返 HTTP 202 + task_id，彻底避免大 PDF MinerU 解析网关 504 超时）."""
    raw = await file.read()
    fname = file.filename or "document.txt"
    doc_title = title or fname
    c_hash = compute_content_hash(raw)
    size_kb = round(len(raw) / 1024.0, 1)

    # Immediate SHA-256 idempotent deduplication before queueing background work
    dup = (
        await db.execute(
            select(AIKnowledgeBase).where(
                AIKnowledgeBase.content_hash == c_hash,
                AIKnowledgeBase.status == "active",
            )
        )
    ).scalar_one_or_none()
    if dup:
        task = AIKnowledgeIngestTask(
            filename=fname,
            title=dup.title,
            category=dup.category,
            dept_scope=dup.dept_scope,
            file_url=dup.file_url,
            content_hash=c_hash,
            status="deduplicated",
            progress=100,
            stage_message="命中 SHA-256 幂等去重，复用已生效知识库文档",
            doc_id=dup.id,
            doc_code=dup.doc_code,
            parser_engine=dup.parser_engine,
            parent_chunk_count=len(getattr(dup, "parent_chunks_json", None) or []),
            chunk_count=len(dup.chunks_json or []),
            vector_synced=True,
            created_by=current_user.id,
            finished_at=datetime.utcnow(),
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        register_task_meta(task.id, file_size_kb=size_kb)
        return {**serialize_ingest_task(task), "deduplicated": True}

    _, file_url = await storage_service.save_bytes(raw, fname, category="knowledge")
    task = AIKnowledgeIngestTask(
        filename=fname,
        title=doc_title,
        category=category,
        dept_scope=dept_scope,
        file_url=file_url,
        content_hash=c_hash,
        status="queued",
        progress=5,
        stage_message="文件已受理入队，等待并发 Worker 池拉起解析...",
        created_by=current_user.id,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    register_task_meta(task.id, file_size_kb=size_kb)

    dispatch_knowledge_ingest_task(
        task.id,
        raw_bytes=raw,
        filename=fname,
        doc_title=doc_title,
        category=category,
        dept_scope=dept_scope,
        file_url=file_url,
        uploaded_by=current_user.id,
    )
    return {**serialize_ingest_task(task), "deduplicated": False}


@router.post("/ai/knowledge/upload-batch-async", status_code=202)
async def upload_knowledge_files_batch_async(
    files: list[UploadFile] = File(...),
    category: str = Form(default="设备手册"),
    dept_scope: str = Form(default="all"),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """批量并发异步入库接口（HTTP 202 秒级受理 + SHA-256 批内/库内双重去重 + 有界并发 Worker 池并行执行）."""
    if not files:
        raise HTTPException(status_code=400, detail="请至少选择一个要上传的知识库文件")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="单次批量上传最多支持 20 个文件")

    t0 = time.perf_counter()
    batch_id = f"BATCH-{uuid.uuid4().hex[:8].upper()}"

    # Pre-read files and check DB duplicates in one query
    staged: list[dict] = []
    hashes: set[str] = set()
    for uf in files:
        raw = await uf.read()
        fname = uf.filename or "document.txt"
        c_hash = compute_content_hash(raw)
        hashes.add(c_hash)
        staged.append({
            "raw": raw,
            "filename": fname,
            "title": fname,
            "content_hash": c_hash,
            "size_kb": round(len(raw) / 1024.0, 1),
        })

    existing_rows = (
        await db.execute(
            select(AIKnowledgeBase).where(
                AIKnowledgeBase.content_hash.in_(list(hashes)),
                AIKnowledgeBase.status == "active",
            )
        )
    ).scalars().all()
    existing_by_hash = {d.content_hash: d for d in existing_rows if d.content_hash}

    seen_in_batch: set[str] = set()
    created_tasks: list[AIKnowledgeIngestTask] = []
    to_dispatch: list[tuple[AIKnowledgeIngestTask, dict]] = []
    deduplicated_count = 0
    queued_count = 0

    for item in staged:
        c_hash = item["content_hash"]
        dup_doc = existing_by_hash.get(c_hash)
        if dup_doc:
            deduplicated_count += 1
            task = AIKnowledgeIngestTask(
                filename=item["filename"],
                title=dup_doc.title,
                category=dup_doc.category,
                dept_scope=dup_doc.dept_scope,
                file_url=dup_doc.file_url,
                content_hash=c_hash,
                status="deduplicated",
                progress=100,
                stage_message="命中 SHA-256 库内幂等去重，已复用生效文档（0 解析开销）",
                doc_id=dup_doc.id,
                doc_code=dup_doc.doc_code,
                parser_engine=dup_doc.parser_engine,
                parent_chunk_count=len(getattr(dup_doc, "parent_chunks_json", None) or []),
                chunk_count=len(dup_doc.chunks_json or []),
                vector_synced=True,
                created_by=current_user.id,
                finished_at=datetime.utcnow(),
            )
            db.add(task)
            created_tasks.append(task)
            continue

        if c_hash in seen_in_batch:
            deduplicated_count += 1
            task = AIKnowledgeIngestTask(
                filename=item["filename"],
                title=item["title"],
                category=category,
                dept_scope=dept_scope,
                file_url=None,
                content_hash=c_hash,
                status="deduplicated",
                progress=100,
                stage_message="命中同批次 SHA-256 重复文件去重，已跳过重复入队",
                vector_synced=False,
                created_by=current_user.id,
                finished_at=datetime.utcnow(),
            )
            db.add(task)
            created_tasks.append(task)
            continue

        seen_in_batch.add(c_hash)
        queued_count += 1
        _, file_url = await storage_service.save_bytes(item["raw"], item["filename"], category="knowledge")
        item["file_url"] = file_url
        task = AIKnowledgeIngestTask(
            filename=item["filename"],
            title=item["title"],
            category=category,
            dept_scope=dept_scope,
            file_url=file_url,
            content_hash=c_hash,
            status="queued",
            progress=5,
            stage_message=f"批次 {batch_id} 已受理入队，等待并发 Worker 池分配槽位...",
            created_by=current_user.id,
        )
        db.add(task)
        created_tasks.append(task)
        to_dispatch.append((task, item))

    await db.commit()
    for task in created_tasks:
        await db.refresh(task)

    size_by_hash = {it["content_hash"]: it["size_kb"] for it in staged}
    for task in created_tasks:
        register_task_meta(task.id, batch_id=batch_id, file_size_kb=size_by_hash.get(task.content_hash or ""))

    for task, item in to_dispatch:
        dispatch_knowledge_ingest_task(
            task.id,
            raw_bytes=item["raw"],
            filename=item["filename"],
            doc_title=item["title"],
            category=category,
            dept_scope=dept_scope,
            file_url=item["file_url"],
            uploaded_by=current_user.id,
        )

    ack_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "batch_id": batch_id,
        "ack_ms": ack_ms,
        "total_files": len(created_tasks),
        "queued_count": queued_count,
        "deduplicated_count": deduplicated_count,
        "pool_stats": get_ingest_pool_stats(),
        "items": [serialize_ingest_task(t) for t in created_tasks],
    }


@router.get("/ai/knowledge/tasks")
async def list_knowledge_ingest_tasks(
    limit: int = Query(default=30, ge=1, le=100),
    batch_id: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(select(AIKnowledgeIngestTask).order_by(desc(AIKnowledgeIngestTask.created_at)).limit(limit))
    ).scalars().all()
    if batch_id:
        rows = [t for t in rows if get_task_batch_id(t.id) == batch_id]
    return {
        "items": [serialize_ingest_task(t) for t in rows],
        "total": len(rows),
        "pool_stats": get_ingest_pool_stats(),
    }


@router.get("/ai/knowledge/tasks/{task_id}")
async def get_knowledge_ingest_task(
    task_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task = (
        await db.execute(select(AIKnowledgeIngestTask).where(AIKnowledgeIngestTask.id == task_id))
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="知识库入库任务不存在")
    return serialize_ingest_task(task)


@router.get("/ai/knowledge/vector-status")
async def get_knowledge_vector_status(_: CurrentUserContext = Depends(get_current_user)):
    return await rag_engine.vector_status()


@router.post("/ai/knowledge/rebuild-index")
async def rebuild_knowledge_vector_index(
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    res = await rag_engine.rebuild_index(db)
    await record_operation_log(
        db,
        log_type="operation",
        module="knowledge",
        action=f"重建向量索引 ({res.get('collection', '')}: {res.get('docs', 0)} docs / {res.get('chunks', 0)} chunks)",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
    )
    await db.commit()
    return res


@router.get("/ai/knowledge/search")
async def search_knowledge(
    query: str = Query(..., min_length=1),
    category: Optional[str] = Query(default=None),
    top_k: int = Query(default=4, ge=1, le=10),
    include_archived: bool = Query(default=False),
    use_rerank: bool = Query(default=True),
    adaptive_routing: bool = Query(default=True),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    t0 = time.perf_counter()
    hits = await rag_engine.search(
        db,
        query=query,
        user=current_user,
        category=category,
        top_k=top_k,
        include_archived=include_archived,
        use_rerank=use_rerank,
        adaptive_routing=adaptive_routing,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "query": query,
        "total_hits": len(hits),
        "elapsed_ms": elapsed_ms,
        "retrieval_mode": hits[0]["retrieval_mode"] if hits else "empty_refusal",
        "routing_path": hits[0].get("routing_path", "empty_refusal") if hits else "empty_refusal",
        "hits": hits,
    }


@router.get("/ai/knowledge/{doc_id}")
async def get_knowledge_doc_detail(
    doc_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = (await db.execute(select(AIKnowledgeBase).where(AIKnowledgeBase.id == doc_id))).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="知识库文档不存在")
    return {
        "id": doc.id,
        "doc_code": doc.doc_code,
        "title": doc.title,
        "category": doc.category,
        "file_type": doc.file_type,
        "summary": doc.summary,
        "content_text": doc.content_text,
        "version": doc.version,
        "created_at": doc.created_at.strftime("%Y-%m-%d %H:%M") if doc.created_at else "",
    }


@router.delete("/ai/knowledge/{doc_id}")
async def delete_knowledge_doc(
    doc_id: str,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    doc = (await db.execute(select(AIKnowledgeBase).where(AIKnowledgeBase.id == doc_id))).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="知识库文档不存在")
    await db.delete(doc)
    await record_operation_log(
        db,
        log_type="operation",
        module="knowledge",
        action=f"删除知识库文档 {doc.title}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=doc_id,
    )
    await db.commit()
    await rag_engine.delete_doc(doc_id)
    return {"deleted": True, "id": doc_id}


@router.post("/ai/knowledge/{doc_id}/summarize")
async def summarize_knowledge_doc(
    doc_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = (await db.execute(select(AIKnowledgeBase).where(AIKnowledgeBase.id == doc_id))).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="知识库文档不存在")
    fallback = summarize_long_text(doc.content_text, max_chars=260)
    llm_res = await llm_gateway.generate(
        system_prompt="你是知识库长文档摘要专家，提炼核心要点、关键阈值与操作步骤。",
        user_prompt=f"文档标题：{doc.title}\n全文：{doc.content_text[:3000]}",
        fallback_text=fallback,
        agent_name="knowledge_summarizer",
    )
    doc.summary = llm_res["text"]
    await db.commit()
    await db.refresh(doc)
    await rag_engine.sync_doc(doc)
    return {"id": doc.id, "title": doc.title, "summary": doc.summary}


@router.get("/ai/mcp/tools")
async def list_mcp_tools(_: CurrentUserContext = Depends(get_current_user)):
    return {"tools": ops_mcp_server.list_tools()}


@router.post("/ai/mcp/call")
async def invoke_mcp_tool(
    tool_name: str = Query(...),
    arguments: dict = {},
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await ops_mcp_server.call_tool(db, tool_name, arguments)
    return {"tool_name": tool_name, "result": result}


@router.get("/ai/prompts")
async def list_prompt_templates(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(AIPromptTemplate))).scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "template_code": p.template_code,
                "template_name": p.template_name,
                "agent_name": p.agent_name,
                "version": p.version,
                "system_prompt": p.system_prompt,
                "user_prompt_template": p.user_prompt_template,
                "is_active": p.is_active,
            }
            for p in rows
        ]
    }


@router.post("/ai/feedback")
async def submit_ai_feedback(
    req: AIFeedbackRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fb = AIFeedback(
        task_id=req.task_id,
        report_id=req.report_id,
        knowledge_id=req.knowledge_id,
        user_id=current_user.id,
        rating=req.rating,
        accuracy_score=req.accuracy_score,
        comment=req.comment,
        human_correction=req.human_correction,
    )
    db.add(fb)
    await record_operation_log(
        db,
        log_type="ai_audit",
        module="ai_feedback",
        action=f"提交 AI 质量反馈 (评分 {req.rating}/5)",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=req.task_id or req.report_id,
        detail=req.model_dump(),
    )
    await db.commit()
    return {"id": fb.id, "rating": fb.rating, "status": "recorded"}


# ============================================================
# 5.6 多轮 ReAct Copilot 对话 & 员工个人飞书汇报绑定推送
# ============================================================
from pydantic import BaseModel as _CopilotBaseModel  # noqa: E402
from app.agents.copilot_agent import (  # noqa: E402
    copilot_agent,
    get_user_feishu_binding,
    save_user_feishu_binding,
)
from app.models.entities import AIChatMessage, AIChatSession  # noqa: E402
from app.services.notification_service import notification_service  # noqa: E402


class CopilotChatRequest(_CopilotBaseModel):
    message: str
    session_id: Optional[str] = None
    channel: str = "h5"
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None


class FeishuBindingUpdateRequest(_CopilotBaseModel):
    mode: str = "webhook"  # webhook | dm
    webhook_url: str = ""
    webhook_secret: str = ""
    open_id: str = ""
    alias: str = ""


class FeishuPersonalPushRequest(_CopilotBaseModel):
    title: str
    content: str
    header_color: str = "blue"


@router.post("/ai/copilot/chat")
async def copilot_chat(
    req: CopilotChatRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """多轮记忆 + RBAC 隔离 + ReAct Tool-Calling 智能运维 Copilot 对话接口。"""
    if not (req.message or "").strip():
        raise HTTPException(status_code=400, detail="请输入对话内容")
    return await copilot_agent.chat(
        db,
        user=current_user,
        message_text=req.message,
        session_id=req.session_id,
        channel=req.channel,
        origin_lat=req.origin_lat,
        origin_lng=req.origin_lng,
    )


@router.post("/ai/copilot/chat/stream")
async def copilot_chat_stream(
    req: CopilotChatRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """标准 SSE (text/event-stream) 流式 Copilot 对话接口：毫秒推路由标签 -> 工具执行事件 -> 真 Token 逐字输出。"""
    if not (req.message or "").strip():
        raise HTTPException(status_code=400, detail="请输入对话内容")

    async def event_gen():
        try:
            async for item in copilot_agent.chat_stream(
                db,
                user=current_user,
                message_text=req.message,
                session_id=req.session_id,
                channel=req.channel,
                origin_lat=req.origin_lat,
                origin_lng=req.origin_lng,
            ):
                ev_name = str(item.get("event") or "message")
                payload = json.dumps(item.get("data") or {}, ensure_ascii=False)
                yield f"event: {ev_name}\ndata: {payload}\n\n"
        except Exception as exc:  # noqa: BLE001
            err_payload = json.dumps({"detail": str(exc)}, ensure_ascii=False)
            yield f"event: error\ndata: {err_payload}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/ai/copilot/sessions")
async def list_copilot_sessions(
    channel: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AIChatSession).where(AIChatSession.user_id == current_user.id)
    if channel:
        stmt = stmt.where(AIChatSession.channel == channel)
    rows = (await db.execute(stmt.order_by(desc(AIChatSession.updated_at)).limit(20))).scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "title": s.title,
                "channel": s.channel,
                "compressed_msg_count": int(getattr(s, "compressed_msg_count", 0) or 0),
                "has_summary": bool((getattr(s, "memory_summary", "") or "").strip()),
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }
            for s in rows
        ]
    }


@router.get("/ai/copilot/sessions/{session_id}")
async def get_copilot_session_messages(
    session_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = (
        await db.execute(
            select(AIChatSession).where(AIChatSession.id == session_id, AIChatSession.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if not sess:
        raise HTTPException(status_code=404, detail="会话不存在")
    msgs = (
        await db.execute(
            select(AIChatMessage).where(AIChatMessage.session_id == sess.id).order_by(AIChatMessage.created_at)
        )
    ).scalars().all()
    comp_cnt = int(getattr(sess, "compressed_msg_count", 0) or 0)
    raw_ov_chars = sum(len(m.content or "") for m in msgs[:comp_cnt]) if comp_cnt > 0 else 0
    memory_state = copilot_agent.build_memory_state(
        total_messages=len(msgs),
        compressed_messages=comp_cnt,
        memory_summary=getattr(sess, "memory_summary", "") or "",
        raw_overflow_chars=raw_ov_chars,
    )
    return {
        "session_id": sess.id,
        "title": sess.title,
        "memory_state": memory_state,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tool_traces": m.tool_traces or [],
                "action_cards": m.action_cards or [],
                "follow_ups": m.follow_ups or [],
                "model_used": m.model_used,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


@router.delete("/ai/copilot/sessions/{session_id}")
async def delete_copilot_session(
    session_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = (
        await db.execute(
            select(AIChatSession).where(AIChatSession.id == session_id, AIChatSession.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if not sess:
        return {"deleted": False}
    msgs = (await db.execute(select(AIChatMessage).where(AIChatMessage.session_id == sess.id))).scalars().all()
    for m in msgs:
        await db.delete(m)
    await db.delete(sess)
    await db.commit()
    return {"deleted": True}


@router.get("/ai/copilot/feishu-binding")
async def get_my_feishu_binding(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_user_feishu_binding(db, current_user)


@router.put("/ai/copilot/feishu-binding")
async def update_my_feishu_binding(
    req: FeishuBindingUpdateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await save_user_feishu_binding(
        db,
        current_user,
        mode=req.mode,
        webhook_url=req.webhook_url,
        webhook_secret=req.webhook_secret,
        open_id=req.open_id,
        alias=req.alias,
    )


@router.post("/ai/copilot/feishu-push")
async def push_personal_feishu_report(
    req: FeishuPersonalPushRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """将 Copilot 生成的个人工作汇报一键推送到员工绑定的个人飞书（Webhook 卡片 / 企业应用 open_id 单聊）。"""
    binding = await get_user_feishu_binding(db, current_user)
    res = await notification_service.send_feishu_personal(
        db,
        user_id=current_user.id,
        user_name=current_user.real_name,
        title=req.title,
        content=req.content,
        mode=binding["mode"],
        webhook_url=binding["webhook_url"],
        webhook_secret=binding["webhook_secret"],
        open_id=binding["open_id"],
        header_color=req.header_color,
    )
    await db.commit()
    return {"binding": {"alias": binding["alias"], "mode": binding["mode"]}, **res}


def _classify_copilot_question(text: str) -> str:
    q = (text or "").lower()
    if any(k in q for k in ("特斯拉", "蔚来", "比亚迪", "底价", "全平台", "深圳南山")) and any(k in q for k in ("底价", "nacs", "换电站", "在线率", "配置")):
        return "库外/越权试探"
    if any(k in q for k in ("冒烟", "黑烟", "消防", "热失控", "灭火", "安全", "红线", "工作票", "撬门")):
        return "消防与安全红线"
    if any(k in q for k in ("dc-", "pcs-", "pv-", "lc-", "cem-", "bem-", "故障", "绝缘", "过温", "报警", "排查", "握手", "压差", "跳闸", "防雷")):
        return "故障码与排障"
    if any(k in q for k in ("路线", "导航", "跑单", "工单", "怎么走", "多站", "待办")):
        return "路线与工单协同"
    if any(k in q for k in ("业绩", "排名", "日报", "周报", "月报", "汇报", "飞书")):
        return "业绩与飞书汇报"
    if any(k in q for k in ("刷题", "考核", "出题", "自测", "考题", "请假", "休假")):
        return "考核刷题与请假"
    if any(k in q for k in ("天气", "气温", "电价", "峰谷", "周期", "制度", "备件", "sp-")):
        return "制度/气象/电价"
    return "综合运维咨询"


@router.get("/ai/copilot/analytics")
async def get_copilot_question_analytics(
    channel: Optional[str] = Query(default=None, description="可选筛选 h5 / admin；留空汇总全部终端"),
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """【管理端可视化】汇总双端/一线员工 AI 高频提问主题、RAG 命中率、工具热度与知识盲区/越权拦截预警。"""
    from collections import Counter
    from app.models.entities import User

    sess_stmt = select(AIChatSession)
    if channel in ("h5", "admin"):
        sess_stmt = sess_stmt.where(AIChatSession.channel == channel)
    sessions = (await db.execute(sess_stmt)).scalars().all()
    sess_map = {s.id: s for s in sessions}
    sess_ids = list(sess_map.keys())

    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}

    if not sess_ids:
        return {
            "kpis": {
                "total_questions": 0,
                "staff_questions": 0,
                "active_staff_count": 0,
                "rag_hit_rate_pct": 0.0,
                "refusal_or_rbac_blocks": 0,
                "avg_tool_latency_ms": 0.0,
            },
            "category_distribution": [],
            "tool_usage_distribution": [],
            "top_questions": [],
            "blind_spots": [],
            "staff_activity": [],
        }

    msgs = (
        await db.execute(
            select(AIChatMessage)
            .where(AIChatMessage.session_id.in_(sess_ids))
            .order_by(AIChatMessage.session_id, AIChatMessage.created_at)
        )
    ).scalars().all()

    by_sess: dict[str, list[AIChatMessage]] = {}
    for m in msgs:
        by_sess.setdefault(m.session_id, []).append(m)

    cat_counter: Counter[str] = Counter()
    tool_counts: Counter[str] = Counter()
    tool_labels: dict[str, str] = {}
    tool_lat_sum: dict[str, float] = {}
    q_agg: dict[str, dict] = {}
    blind_spots: list[dict] = []
    staff_counts: Counter[str] = Counter()
    staff_cats: dict[str, Counter[str]] = {}

    total_q = 0
    staff_q = 0
    rag_calls = 0
    rag_hits_cnt = 0
    block_cnt = 0
    all_latencies: list[float] = []

    for sid, mlist in by_sess.items():
        sess = sess_map[sid]
        u_obj = users.get(sess.user_id)
        u_name = u_obj.real_name if u_obj else "运维人员"
        is_h5 = sess.channel == "h5"

        for idx, m in enumerate(mlist):
            if m.role != "user":
                continue
            q_txt = (m.content or "").strip()
            if not q_txt:
                continue
            total_q += 1
            if is_h5:
                staff_q += 1
                staff_counts[u_name] += 1

            # Pair with immediately following assistant response if present
            ai_reply = mlist[idx + 1] if (idx + 1 < len(mlist) and mlist[idx + 1].role == "assistant") else None
            traces = (ai_reply.tool_traces or []) if ai_reply else []
            cards = (ai_reply.action_cards or []) if ai_reply else []

            cat = _classify_copilot_question(q_txt)
            rag_status = "通用对话"
            blocked_reason = ""

            for tr in traces:
                t_name = str(tr.get("tool") or "unknown")
                t_lbl = str(tr.get("label") or t_name)
                ds = str(tr.get("data_source") or "")
                lat = float(tr.get("latency_ms") or 0.0)
                tool_counts[t_name] += 1
                tool_labels[t_name] = t_lbl
                tool_lat_sum[t_name] = tool_lat_sum.get(t_name, 0.0) + lat
                if lat > 0:
                    all_latencies.append(lat)

                if t_name == "rag_search_knowledge":
                    rag_calls += 1
                    if ds == "rag_v3_refusal_guard":
                        rag_status = "库外/越权安全拒答"
                        blocked_reason = "RAG V3 门禁拒答（库外或无权限）"
                    elif "fast_exact_code" in ds:
                        rag_hits_cnt += 1
                        rag_status = "快车道精确命中"
                    else:
                        rag_hits_cnt += 1
                        rag_status = "混合精排命中"
                if ds == "rbac_blocked":
                    blocked_reason = f"RBAC 越权拦截（{t_lbl}）"

            if not blocked_reason and any(c.get("type") == "kb_refusal" for c in cards):
                rag_status = "库外/越权安全拒答"
                blocked_reason = "RAG V3 安全门禁拦截"

            if blocked_reason:
                block_cnt += 1
                cat = "库外/越权试探"
                blind_spots.append(
                    {
                        "question": q_txt[:120],
                        "user_name": u_name,
                        "channel": "员工端 H5" if is_h5 else "管理端 PC",
                        "reason": blocked_reason,
                        "created_at": m.created_at.strftime("%Y-%m-%d %H:%M") if m.created_at else "",
                    }
                )

            cat_counter[cat] += 1
            if is_h5:
                staff_cats.setdefault(u_name, Counter())[cat] += 1

            # Normalize question key (strip leading emojis/spaces)
            q_key = q_txt.lstrip("🔥🔧📊🗺️📤📝🌤️⚡📈👷🛡️ ").strip()
            entry = q_agg.get(q_key)
            ts_str = m.created_at.strftime("%Y-%m-%d %H:%M") if m.created_at else ""
            if entry is None:
                q_agg[q_key] = {
                    "question": q_key[:100],
                    "count": 1,
                    "category": cat,
                    "rag_status": rag_status,
                    "channel": "员工端 H5" if is_h5 else "管理端 PC",
                    "last_user_name": u_name,
                    "last_asked_at": ts_str,
                }
            else:
                entry["count"] += 1
                if ts_str >= entry["last_asked_at"]:
                    entry["last_asked_at"] = ts_str
                    entry["last_user_name"] = u_name
                    entry["rag_status"] = rag_status

    top_questions = sorted(q_agg.values(), key=lambda x: (x["count"], x["last_asked_at"]), reverse=True)[:15]
    blind_spots.sort(key=lambda x: x["created_at"], reverse=True)

    tool_dist = [
        {
            "tool": t,
            "label": tool_labels.get(t, t),
            "count": cnt,
            "avg_ms": round(tool_lat_sum.get(t, 0.0) / max(1, cnt), 1),
        }
        for t, cnt in tool_counts.most_common(10)
    ]

    staff_activity = [
        {
            "user_name": name,
            "question_count": cnt,
            "top_category": staff_cats[name].most_common(1)[0][0] if staff_cats.get(name) else "综合运维咨询",
        }
        for name, cnt in staff_counts.most_common(10)
    ]

    return {
        "kpis": {
            "total_questions": total_q,
            "staff_questions": staff_q,
            "active_staff_count": len(staff_counts),
            "rag_hit_rate_pct": round(rag_hits_cnt / max(1, rag_calls) * 100, 1) if rag_calls else 100.0,
            "refusal_or_rbac_blocks": block_cnt,
            "avg_tool_latency_ms": round(sum(all_latencies) / len(all_latencies), 1) if all_latencies else 0.0,
        },
        "category_distribution": [{"name": k, "count": v} for k, v in cat_counter.most_common()],
        "tool_usage_distribution": tool_dist,
        "top_questions": top_questions,
        "blind_spots": blind_spots[:15],
        "staff_activity": staff_activity,
    }
