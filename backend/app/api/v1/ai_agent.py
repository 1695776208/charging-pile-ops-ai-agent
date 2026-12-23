from __future__ import annotations

from datetime import date, datetime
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
    AIPromptTemplate,
    AIReport,
)
from app.rag.engine import chunk_text, parse_document_bytes, rag_engine, summarize_long_text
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
    fallback = (
        f"【AI 运维助手回答】针对您的问题「{req.question}」：\n"
        + (f"1. **知识库依据（《{top_ref['title']}》）**：{top_ref['snippet'][:240]}\n" if top_ref else "")
        + (f"2. **报告下钻上下文**：已结合所选运维报告指标进行交叉核验。\n" if report_context else "")
        + f"3. **实时运行参考**：当前监测站点 SOC {mcp_energy['soc_pct']}%、SOH {mcp_energy['soh_pct']}%、电芯最高温 {mcp_energy['cell_max_temp_c']}℃。\n"
        + "4. **建议动作**：如需将上述分析转化为工单，可在 AI Agent 中心一键启动智能调度工作流并人工确认下发。"
    )
    llm_res = await llm_gateway.generate(
        system_prompt="你是充电桩与储能电站运维专家助手。请用清晰简洁的纯中文分点作答，禁止使用#、*、|、---等任何Markdown符号。",
        user_prompt=f"问题：{req.question}\n{report_context}\n知识库参考：{[h['title'] for h in rag_hits]}\n实时运行参考：SOC {mcp_energy['soc_pct']}%，SOH {mcp_energy['soh_pct']}%",
        fallback_text=fallback,
        agent_name="assistant",
    )
    return {
        "question": req.question,
        "answer": clean_plain_text(llm_res["text"], max_len=800),
        "references": rag_hits,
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
    cnt = (await db.execute(select(func.count(AIKnowledgeBase.id)))).scalar() or 0
    doc = AIKnowledgeBase(
        doc_code=f"KB-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:03d}",
        title=req.title,
        category=req.category,
        file_type="md",
        content_text=req.content_text,
        summary=summarize_long_text(req.content_text),
        chunks_json=chunk_text(req.content_text),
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
    """Section 4.7: 多格式文档上传解析 (PDF / Word / Excel / PPT / 图片OCR / txt)."""
    raw = await file.read()
    fname = file.filename or "document.txt"
    _, file_url = await storage_service.save_bytes(raw, fname, category="knowledge")
    file_type, extracted = parse_document_bytes(fname, raw)
    cnt = (await db.execute(select(func.count(AIKnowledgeBase.id)))).scalar() or 0

    doc = AIKnowledgeBase(
        doc_code=f"KB-UP-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:03d}",
        title=title or fname,
        category=category,
        file_type=file_type,
        file_url=file_url,
        content_text=extracted,
        summary=summarize_long_text(extracted),
        chunks_json=chunk_text(extracted),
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
        "summary": doc.summary,
        "chunk_count": len(doc.chunks_json),
        "vector_synced": vector_synced,
        "extracted_preview": extracted[:300],
    }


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
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    hits = await rag_engine.search(db, query=query, user=current_user, category=category, top_k=top_k)
    return {"query": query, "hits": hits}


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
    return {
        "session_id": sess.id,
        "title": sess.title,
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
