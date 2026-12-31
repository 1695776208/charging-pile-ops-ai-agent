from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select

from app.agents.checkpointer import PersistentCheckpointerManager

from app.agents.llm_client import clean_plain_text, llm_gateway
from app.agents.multi_agents import (
    fault_diagnosis_agent,
    inspection_report_agent,
    report_orchestrator_agent,
)
from app.agents.solver import hybrid_solver
from app.core import database
from app.core.config import get_settings
from app.core.observability import metrics_registry, record_operation_log
from app.core.ws_manager import ws_manager
from app.models.entities import (
    AIAgentTask,
    AIAgentTrace,
    AIExceptionEvent,
    ChargingPile,
    FaultReport,
    InspectionRecord,
    Message,
    Role,
    Station,
    SysParam,
    User,
    WorkOrder,
    WorkOrderSubtask,
)
from app.services.work_order_service import create_work_order_with_subtasks


# ============================================================
# 严格对齐技术方案 4.2 MaintenanceState 状态定义
# ============================================================
class MaintenanceState(TypedDict, total=False):
    task_id: str
    tenant_id: str
    project_id: str
    station_id: str
    schedule_date: str
    time_window: str
    status: str

    # 数据快照
    work_orders: List[Dict[str, Any]]
    work_order_subtasks: List[Dict[str, Any]]
    faults: List[Dict[str, Any]]
    inspections: List[Dict[str, Any]]
    assets: List[Dict[str, Any]]
    users: List[Dict[str, Any]]
    roles: List[Dict[str, Any]]
    messages: List[Dict[str, Any]]
    statistics: List[Dict[str, Any]]
    report_data: Dict[str, Any]

    # 规则
    hard_constraints: Dict[str, Any]
    soft_constraints: Dict[str, Any]
    rule_version: str
    relax_attempt: int

    # 校验
    validation_errors: List[str]
    validation_warnings: List[str]

    # 方案
    candidate_plans: List[Dict[str, Any]]
    scored_plans: List[Dict[str, Any]]
    selected_plan: Optional[Dict[str, Any]]
    plan_explanation: Optional[str]

    # 人工确认
    confirmation: Optional[Dict[str, Any]]

    # 执行
    dispatch_result: Optional[Dict[str, Any]]

    # 异常与重排
    exception_events: List[Dict[str, Any]]
    replan_count: int
    impact_analysis: Dict[str, Any]

    # 报告与消息轨迹
    report: Optional[str]
    agent_messages: List[Any]


async def _record_node_step(
    task_id: str,
    node_name: str,
    agent_name: str,
    status: str,
    message: str,
    progress: int,
    duration_ms: int = 0,
    model_name: str = "deterministic-solver",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    error_msg: Optional[str] = None,
    input_summary: Optional[dict] = None,
    output_summary: Optional[dict] = None,
    extra_task_updates: Optional[dict] = None,
) -> None:
    metrics_registry.record_agent_node(node_name, duration_ms / 1000.0)
    await ws_manager.broadcast(task_id, node_name, status, message, progress)
    async with database.AsyncSessionLocal() as db:
        task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
        if task:
            task.current_node = node_name
            task.progress = progress
            if status in ("waiting_confirmation", "completed", "failed", "running", "replanning"):
                task.status = status
            if extra_task_updates:
                for k, v in extra_task_updates.items():
                    if hasattr(task, k):
                        setattr(task, k, v)
        db.add(
            AIAgentTrace(
                task_id=task_id,
                node_name=node_name,
                agent_name=agent_name,
                status=status,
                duration_ms=duration_ms,
                model_name=model_name or "deterministic-solver",
                prompt_tokens=int(prompt_tokens or 0),
                completion_tokens=int(completion_tokens or 0),
                input_summary=input_summary or {},
                output_summary=output_summary or {},
                error_msg=error_msg,
            )
        )
        await db.commit()


# ============================================================
# 严格对齐技术方案 4.3 & 4.4 & 5.5 各节点实现
# ============================================================
async def load_task(state: MaintenanceState) -> MaintenanceState:
    t0 = time.perf_counter()
    task_id = state["task_id"]
    async with database.AsyncSessionLocal() as db:
        task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
        if not task:
            return {"validation_errors": [f"任务 {task_id} 不存在"], "status": "failed"}
        payload = task.input_payload or {}
        out: MaintenanceState = {
            "task_id": task.id,
            "tenant_id": task.tenant_id or "default-tenant",
            "project_id": task.project_id or payload.get("project_id") or "",
            "station_id": task.station_id or payload.get("station_id") or "",
            "schedule_date": task.schedule_date or str(date.today()),
            "time_window": task.time_window or "08:00-18:00",
            "status": "running",
            "rule_version": task.rule_version or "v1.0.0",
            "replan_count": task.replan_count or 0,
            "relax_attempt": 0,
            "validation_errors": [],
            "validation_warnings": [],
            "exception_events": [],
            "report_data": payload,
        }
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "load_task", "orchestrator", "running", "已加载任务元数据与时间窗配置", 8, ms,
        output_summary={"schedule_date": out["schedule_date"], "time_window": out["time_window"]},
    )
    return out


async def data_perception(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 使用 asyncio.gather 并行拉取工单、故障、巡检、资产、用户、规则快照。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    proj_id = state.get("project_id")
    payload = state.get("report_data") or {}
    target_station_ids = payload.get("station_ids") or ([state["station_id"]] if state.get("station_id") else [])

    async def _fetch_stations():
        async with database.AsyncSessionLocal() as db:
            stmt = select(Station)
            if target_station_ids:
                stmt = stmt.where(Station.id.in_(target_station_ids))
            elif proj_id:
                stmt = stmt.where(Station.project_id == proj_id)
            else:
                # Never mix cross-province stations: default to first project's stations
                first_st = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
                if first_st:
                    stmt = stmt.where(Station.project_id == first_st.project_id)
            rows = (await db.execute(stmt)).scalars().all()
            if not rows:
                first_st = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
                if first_st:
                    rows = (await db.execute(select(Station).where(Station.project_id == first_st.project_id))).scalars().all()
            return [
                {
                    "id": s.id,
                    "project_id": s.project_id,
                    "station_code": s.station_code,
                    "station_name": s.station_name,
                    "latitude": s.latitude,
                    "longitude": s.longitude,
                    "terrain_type": s.terrain_type,
                    "gun_count": s.gun_count,
                }
                for s in rows
            ]

    async def _fetch_users():
        async with database.AsyncSessionLocal() as db:
            eff_proj = proj_id
            if not eff_proj and target_station_ids:
                st0 = (await db.execute(select(Station).where(Station.id == target_station_ids[0]))).scalar_one_or_none()
                if st0:
                    eff_proj = st0.project_id
            elif not eff_proj:
                st0 = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
                if st0:
                    eff_proj = st0.project_id

            stmt = select(User).where(User.is_active == True)  # noqa: E712
            if eff_proj:
                stmt = stmt.where(User.project_id == eff_proj)
            rows = (await db.execute(stmt)).scalars().all()
            if not rows:
                rows = (await db.execute(select(User).where(User.is_active == True))).scalars().all()  # noqa: E712

            role_map = {r.id: r for r in (await db.execute(select(Role))).scalars().all()}
            field_rows = [
                u for u in rows
                if u.role_id in role_map and role_map[u.role_id].data_scope == "personal"
            ]
            if not field_rows:
                field_rows = [
                    u for u in rows
                    if u.role_id in role_map and role_map[u.role_id].data_scope in ("personal", "station")
                ]
            if field_rows:
                rows = field_rows

            active_orders = (
                await db.execute(select(WorkOrder).where(WorkOrder.status.in_(["待接单", "待完成"])))
            ).scalars().all()
            load_map: dict[str, int] = {}
            for o in active_orders:
                if o.inspector_id:
                    load_map[o.inspector_id] = load_map.get(o.inspector_id, 0) + 1

            return [
                {
                    "id": u.id,
                    "username": u.username,
                    "real_name": u.real_name,
                    "station_id": u.station_id,
                    "skills": u.skills or [],
                    "shift_status": u.shift_status,
                    "is_active": u.is_active,
                    "active_order_count": load_map.get(u.id, 0),
                }
                for u in rows
            ]

    async def _fetch_orders_faults_inspections():
        async with database.AsyncSessionLocal() as db:
            orders = (await db.execute(select(WorkOrder).limit(30))).scalars().all()
            subs = (await db.execute(select(WorkOrderSubtask).limit(60))).scalars().all()
            faults = (await db.execute(select(FaultReport).limit(20))).scalars().all()
            insps = (await db.execute(select(InspectionRecord).limit(20))).scalars().all()
            roles = (await db.execute(select(Role))).scalars().all()
            msgs = (await db.execute(select(Message).limit(20))).scalars().all()
            return (
                [{"id": o.id, "order_no": o.order_no, "order_type": o.order_type, "status": o.status, "time_status": o.time_status} for o in orders],
                [{"id": s.id, "work_order_id": s.work_order_id, "station_id": s.station_id, "sequence": s.sequence, "status": s.status, "is_locked": s.is_locked} for s in subs],
                [{"id": f.id, "fault_no": f.fault_no, "station_id": f.station_id, "pile_asset_code": f.pile_asset_code, "fault_level": f.fault_level, "description": f.description, "status": f.status} for f in faults],
                [{"id": r.id, "subtask_id": r.subtask_id, "abnormal_count": r.abnormal_count, "remark": r.remark or "", "images": r.images or []} for r in insps],
                [{"id": r.id, "role_code": r.role_code, "data_scope": r.data_scope} for r in roles],
                [{"id": m.id, "msg_type": m.msg_type, "title": m.title} for m in msgs],
            )

    assets, users, (orders, subs, faults, insps, roles, msgs) = await asyncio.gather(
        _fetch_stations(), _fetch_users(), _fetch_orders_faults_inspections()
    )

    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "data_perception", "data_perception", "running",
        f"并行感知完成：站点 {len(assets)} 座、在岗人员 {len(users)} 名、工单 {len(orders)} 单、故障 {len(faults)} 条",
        18, ms,
        output_summary={"stations": len(assets), "users": len(users), "faults": len(faults)},
    )
    return {
        "assets": assets,
        "users": users,
        "work_orders": orders,
        "work_order_subtasks": subs,
        "faults": faults,
        "inspections": insps,
        "roles": roles,
        "messages": msgs,
        "statistics": [],
    }


async def constraint_parse(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 规则中心配置解析为硬/软约束并固化规则版本。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    payload = state.get("report_data") or {}
    async with database.AsyncSessionLocal() as db:
        wo_param = (await db.execute(select(SysParam).where(SysParam.param_key == "work_order_rules"))).scalar_one_or_none()
        insp_param = (await db.execute(select(SysParam).where(SysParam.param_key == "inspection_rules"))).scalar_one_or_none()

    wo_rules = wo_param.param_value if wo_param else {"max_daily_subtasks_per_staff": 6, "max_replan_count": 3}
    insp_rules = insp_param.param_value if insp_param else {"gps_max_distance_meters": 500}
    rule_version = wo_param.rule_version if wo_param else "v1.0.0"

    hard_constraints = {
        "order_type": payload.get("order_type", "巡视"),
        "inspect_frequency": payload.get("inspect_frequency", "日"),
        "inspect_cycle_count": int(payload.get("inspect_cycle_count", 1)),
        "inspect_count": int(payload.get("inspect_count", 1)),
        "max_daily_subtasks_per_staff": int(payload.get("max_daily_subtasks_per_staff", wo_rules.get("max_daily_subtasks_per_staff", 6))),
        "max_replan_count": int(wo_rules.get("max_replan_count", 3)),
        "gps_max_distance_meters": int(insp_rules.get("gps_max_distance_meters", 500)),
        "lock_completed_on_replan": True,
    }
    soft_constraints = {
        "prefer_local_station_staff": True,
        "balance_workload_weight": 0.30,
        "minimize_travel_distance_weight": 0.25,
        "skill_match_weight": 0.25,
        "sla_priority_weight": 0.20,
    }
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "constraint_parse", "rule_engine", "running",
        f"规则解析完成（版本 {rule_version}）：单人日承载上限 {hard_constraints['max_daily_subtasks_per_staff']} 子任务",
        28, ms,
        output_summary={"rule_version": rule_version, "hard_constraints": hard_constraints},
        extra_task_updates={"rule_version": rule_version},
    )
    return {
        "hard_constraints": hard_constraints,
        "soft_constraints": soft_constraints,
        "rule_version": rule_version,
    }


async def rule_validation(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 确定性校验数据完整性、规则冲突与权限冲突。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    errors: list[str] = []
    warnings: list[str] = []
    hc = state.get("hard_constraints") or {}
    if hc.get("order_type") not in ("巡视", "特巡", "消缺", "设备检查", "其他"):
        errors.append(f"不支持的工单类型: {hc.get('order_type')}")
    if not state.get("assets"):
        errors.append("未感知到有效目标站点资产数据")
    if not state.get("users"):
        errors.append("当前无在岗可用运维人员")
    if len(state.get("assets") or []) > 5:
        warnings.append("单次调度涉及超过5座站点，建议优先关注跨站里程评分")

    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "rule_validation", "rule_validator", "running",
        "规则与数据完整性校验通过" if not errors else f"规则校验发现 {len(errors)} 项硬冲突",
        36, ms,
        output_summary={"errors": errors, "warnings": warnings},
    )
    return {"validation_errors": errors, "validation_warnings": warnings}


async def work_order_generation(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: OR-Tools CP-SAT + 启发式混合求解生成工单与子任务多方案。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    hc = state.get("hard_constraints") or {}
    solved = hybrid_solver.solve_candidate_plans(
        stations=state.get("assets") or [],
        staff=state.get("users") or [],
        order_type=hc.get("order_type", "巡视"),
        inspect_frequency=hc.get("inspect_frequency", "日"),
        inspect_cycle_count=int(hc.get("inspect_cycle_count", 1)),
        inspect_count=int(hc.get("inspect_count", 1)),
        hard_constraints=hc,
        schedule_date=state.get("schedule_date") or str(date.today()),
    )
    ms = int((time.perf_counter() - t0) * 1000)
    if not solved["feasible"]:
        await _record_node_step(
            task_id, "work_order_generation", "work_order_scheduler", "running",
            f"求解无可行解，准备进入约束松弛节点：{solved.get('reason')}", 44, ms,
        )
        return {"candidate_plans": [], "scored_plans": []}

    await _record_node_step(
        task_id, "work_order_generation", "work_order_scheduler", "running",
        f"混合求解器({solved['solver_engine']})已生成 {len(solved['candidate_plans'])} 套候选方案",
        48, ms,
        output_summary={"formula": solved["subtask_formula"], "top_score": solved["scored_plans"][0]["scores"]["total_score"]},
        extra_task_updates={"candidate_plans": solved["candidate_plans"], "scored_plans": solved["scored_plans"]},
    )
    return {
        "candidate_plans": solved["candidate_plans"],
        "scored_plans": solved["scored_plans"],
    }


async def relax_constraints(state: MaintenanceState) -> MaintenanceState:
    """Section 5.5: 当硬约束无解时可控松弛单人日负荷上限，防止求解死循环。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    attempt = int(state.get("relax_attempt", 0)) + 1
    hc = dict(state.get("hard_constraints") or {})
    hc["max_daily_subtasks_per_staff"] = int(hc.get("max_daily_subtasks_per_staff", 6)) + 10
    warnings = list(state.get("validation_warnings") or [])
    warnings.append(f"第{attempt}次约束松弛：临时提高单人日负荷上限至 {hc['max_daily_subtasks_per_staff']}")
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "relax_constraints", "rule_engine", "running",
        f"已执行约束松弛(第{attempt}次)，重新求解中", 46, ms,
    )
    return {"hard_constraints": hc, "relax_attempt": attempt, "validation_warnings": warnings}


async def task_scheduling(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 任务分配、人员排班、路线规划与多方案对比解释。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    scored = state.get("scored_plans") or []
    top = scored[0] if scored else {}
    fallback = (
        f"系统优先推荐【{top.get('plan_name', '方案A')}】（综合推荐分 {top.get('scores', {}).get('total_score', 90)} 分），"
        f"拟下发 {top.get('total_subtasks', 1)} 条工单指令，涉及 {top.get('staff_count', 1)} 位在岗运维员，"
        f"预计总跨站路程仅 {top.get('estimated_total_km', 0)} 公里。您可在下方明细表直接核对或微调人员后一键派单。"
    )
    llm_res = await llm_gateway.generate(
        system_prompt="你是充电桩运维排班助手。请用2句简洁易懂的纯中文向调度员说明为什么推荐排名第一的方案，严禁使用#、*、|、---等任何Markdown符号。",
        user_prompt=f"三套方案对比：{[{p['plan_name']: {'评分': p['scores']['total_score'], '路程km': p['estimated_total_km'], '工单数': p['total_subtasks']}} for p in scored]}",
        fallback_text=fallback,
        agent_name="task_scheduling",
    )
    clean_exp = clean_plain_text(llm_res["text"], max_len=240)
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "task_scheduling", "task_scheduling", "running",
        f"排班与路线规划完成，综合推荐 {top.get('plan_name', '方案A')}", 58, ms,
        model_name=llm_res.get("model") or "deterministic-solver",
        prompt_tokens=llm_res.get("prompt_tokens", 0),
        completion_tokens=llm_res.get("completion_tokens", 0),
        error_msg=llm_res.get("fallback_reason"),
        output_summary={"recommended_plan_id": top.get("plan_id", "A")},
        extra_task_updates={"selected_plan": top, "plan_explanation": clean_exp},
    )
    return {"selected_plan": top, "plan_explanation": clean_exp}


async def inspection_processing(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 巡检记录处理与异常识别 (规则引擎 + OCR)."""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    async with database.AsyncSessionLocal() as db:
        insps = state.get("inspections") or []
        first_id = insps[0]["id"] if insps else None
        insp_summary = await inspection_report_agent.generate_inspection_report(db, record_id=first_id)
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "inspection_processing", "inspection_report", "running",
        f"巡检记录与视觉OCR分析完成，当前风险评级：{insp_summary['risk_level']}", 68, ms,
        model_name=insp_summary.get("model_used") or "deterministic-solver",
        prompt_tokens=insp_summary.get("prompt_tokens", 0),
        completion_tokens=insp_summary.get("completion_tokens", 0),
        error_msg=insp_summary.get("fallback_reason"),
        output_summary={"risk_level": insp_summary["risk_level"]},
    )
    rd = dict(state.get("report_data") or {})
    rd["inspection_analysis"] = insp_summary
    return {"report_data": rd}


async def fault_diagnosis(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 结合 RAG 知识库与历史工单执行故障根因分析。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    faults = state.get("faults") or []
    target_fault = faults[0] if faults else {"description": "站内充电桩预防性健康检查", "pile_asset_code": "", "fault_level": "一般"}
    async with database.AsyncSessionLocal() as db:
        diag = await fault_diagnosis_agent.diagnose(
            db,
            description=target_fault.get("description", ""),
            fault_id=target_fault.get("id"),
            station_id=target_fault.get("station_id") or state.get("station_id") or None,
            pile_asset_code=target_fault.get("pile_asset_code", ""),
            fault_level=target_fault.get("fault_level", "一般"),
        )
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "fault_diagnosis", "fault_diagnosis", "running",
        f"RAG 故障根因诊断完成（命中 {len(diag['rag_references'])} 篇知识库文档）", 78, ms,
        model_name=diag.get("model_used") or "deterministic-solver",
        prompt_tokens=diag.get("prompt_tokens", 0),
        completion_tokens=diag.get("completion_tokens", 0),
        error_msg=diag.get("fallback_reason"),
        output_summary={"confidence": diag["confidence"], "root_causes": diag["root_causes"][:2]},
    )
    rd = dict(state.get("report_data") or {})
    rd["fault_diagnosis"] = diag
    return {"report_data": rd}


async def report_generation(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 汇总多 Agent 分析结果生成运维分析建议报告。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    rd = state.get("report_data") or {}
    rtype = rd.get("report_type", "instant")
    async with database.AsyncSessionLocal() as db:
        rep = await report_orchestrator_agent.generate_and_save_report(
            db,
            report_type=rtype if rtype in ("daily", "weekly", "monthly", "instant") else "instant",
            project_id=state.get("project_id") or None,
            station_id=state.get("station_id") or None,
            push_channels=["in_app"],
        )
        await record_operation_log(
            db,
            log_type="plan_audit",
            module="ai_workflow",
            action=f"生成多方案与运维报告等待人工确认 ({task_id[:8]})",
            target_id=task_id,
            detail={
                "rule_version": state.get("rule_version"),
                "scored_plans_count": len(state.get("scored_plans") or []),
                "report_no": rep["report_no"],
            },
        )
        await db.commit()

    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "report_generation", "report_orchestrator", "running",
        f"运维分析报告 {rep['report_no']} 已生成，准备进入人工确认中断点", 86, ms,
        output_summary={"report_no": rep["report_no"]},
        extra_task_updates={"report_text": rep["markdown_text"]},
    )
    rd2 = dict(rd)
    rd2["generated_report_id"] = rep["id"]
    rd2["generated_report_no"] = rep["report_no"]
    return {"report": rep["markdown_text"], "report_data": rd2}


async def human_confirmation(state: MaintenanceState) -> MaintenanceState:
    """严格对齐技术方案 4.8: LangGraph interrupt() 暂停工作流等待人工确认方案。"""
    task_id = state["task_id"]
    scored = state.get("scored_plans") or []
    recommended = scored[0] if scored else state.get("selected_plan") or {}
    await _record_node_step(
        task_id, "human_confirmation", "human_in_the_loop", "waiting_confirmation",
        "已暂停等待运维主管人工比选确认方案（支持选择A/B/C方案或微调后恢复执行）", 90, 5,
        output_summary={"recommended_plan": recommended.get("plan_id", "A")},
        extra_task_updates={
            "scored_plans": scored,
            "selected_plan": recommended,
            "plan_explanation": state.get("plan_explanation", ""),
        },
    )
    decision = interrupt(
        {
            "task_id": task_id,
            "plans": scored,
            "recommended": recommended,
            "explanation": state.get("plan_explanation", ""),
        }
    )
    return {"confirmation": decision}


async def _execute_plan_dispatch_db(
    task_id: str,
    conf: dict[str, Any],
    scored_plans: list[dict[str, Any]],
    fallback_order_type: str = "巡视",
    fallback_project_id: str = "",
    operator_name: str = "AI智能排班",
) -> dict[str, Any]:
    """DB-backed idempotent dispatch: creates one real WorkOrder per planned station/staff assignment."""
    chosen_id = conf.get("plan_id", "A")
    chosen = next((p for p in scored_plans if p.get("plan_id") == chosen_id), scored_plans[0] if scored_plans else {})
    assignments = list(chosen.get("assignments") or [])

    # Apply manual dispatcher overrides (adjustments: [{sequence, assignee_id}])
    override_map = {
        int(adj["sequence"]): adj["assignee_id"]
        for adj in (conf.get("adjustments") or [])
        if "sequence" in adj and adj.get("assignee_id")
    }

    created_orders: list[dict[str, Any]] = []
    async with database.AsyncSessionLocal() as db:
        task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
        if task and task.dispatch_result and task.dispatch_result.get("work_orders"):
            return task.dispatch_result

        user_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
        st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}

        # Group by (station_id, assignee_id) so each station+staff gets one crystal-clear work order
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for item in assignments:
            seq = int(item.get("sequence", 1))
            final_uid = override_map.get(seq, item.get("assignee_id") or "")
            item["assignee_id"] = final_uid
            if final_uid in user_map:
                item["assignee_name"] = user_map[final_uid].real_name
            key = (item.get("station_id", ""), final_uid)
            grouped.setdefault(key, []).append(item)

        # If this AI dispatch originated from an existing「待派单」parent order, mark it cleanly closed/dispatched
        src_wo_id = (task.input_payload or {}).get("source_work_order_id") if task else None
        eff_freq = (task.input_payload or {}).get("inspect_frequency", "日") if task else "日"
        if src_wo_id:
            src_wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == src_wo_id))).scalar_one_or_none()
            if src_wo and src_wo.status == "待派单":
                await db.delete(src_wo)
                await db.flush()

        for (st_id, uid), rows in grouped.items():
            st_obj = st_map.get(st_id)
            if not st_obj:
                continue
            otype = rows[0].get("order_type") or fallback_order_type
            p_dates = sorted([date.fromisoformat(r["plan_date"]) for r in rows if r.get("plan_date")] or [date.today()])
            s_date = p_dates[0]
            e_date = max(p_dates[-1], s_date + timedelta(days=1))
            wo, _, _ = await create_work_order_with_subtasks(
                db,
                order_name=f"{st_obj.station_name}{otype}任务（AI派单）",
                order_type=otype,
                project_id=st_obj.project_id or fallback_project_id,
                station_id=st_obj.id,
                station_ids=[st_obj.id],
                inspector_id=uid or None,
                inspect_start_date=s_date,
                inspect_end_date=e_date,
                inspect_frequency=eff_freq,
                inspect_cycle_count=1,
                inspect_count=len(rows),
                time_status="正常",
                remark=f"由 AI 智能排班（{chosen.get('plan_name', '方案' + chosen_id)}）一键下发",
                operator_name=operator_name,
            )
            created_orders.append(
                {
                    "id": wo.id,
                    "order_no": wo.order_no,
                    "order_name": wo.order_name,
                    "order_type": wo.order_type,
                    "station_id": st_obj.id,
                    "station_name": st_obj.station_name,
                    "inspector_id": uid,
                    "inspector_name": user_map[uid].real_name if uid in user_map else "未指派",
                    "status": wo.status,
                }
            )

        first_wo = created_orders[0] if created_orders else {}
        dispatch_res = {
            "idempotent_key": f"dispatch-{task_id}-{chosen_id}",
            "approved_plan_id": chosen_id,
            "approved_plan_name": chosen.get("plan_name", f"方案{chosen_id}"),
            "work_order_id": first_wo.get("id"),
            "work_order_no": first_wo.get("order_no"),
            "work_orders": created_orders,
            "dispatched_count": len(created_orders),
            "dispatched_assignments": len(assignments),
            "dispatched_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            "adjustments": conf.get("adjustments", []),
        }
        if task:
            task.status = "completed"
            task.current_node = "dispatch_execution"
            task.progress = 100
            task.selected_plan = chosen
            task.confirmation = conf
            task.dispatch_result = dispatch_res
        await record_operation_log(
            db,
            log_type="dispatch_audit",
            module="ai_workflow",
            action=f"确认 {chosen.get('plan_name', '方案' + chosen_id)} 并下达 {len(created_orders)} 条工单指令",
            target_id=task_id,
            detail=dispatch_res,
        )
        await db.commit()
    return dispatch_res


async def dispatch_execution(state: MaintenanceState) -> MaintenanceState:
    """Section 4.4: 幂等下发员工端、按站点与人员逐条落库工单并记录下发审计。"""
    t0 = time.perf_counter()
    task_id = state["task_id"]
    conf = state.get("confirmation") or {"approved": True, "plan_id": "A"}
    scored = state.get("scored_plans") or []
    hc = state.get("hard_constraints") or {}
    dispatch_res = await _execute_plan_dispatch_db(
        task_id=task_id,
        conf=conf,
        scored_plans=scored,
        fallback_order_type=hc.get("order_type", "巡视"),
        fallback_project_id=state.get("project_id") or "",
    )
    chosen_id = conf.get("plan_id", "A")
    chosen = next((p for p in scored if p.get("plan_id") == chosen_id), scored[0] if scored else {})

    ms = int((time.perf_counter() - t0) * 1000)
    metrics_registry.inc_agent_event("workflow_dispatched")
    await _record_node_step(
        task_id, "dispatch_execution", "dispatcher", "completed",
        f"已成功下达 {dispatch_res['dispatched_count']} 条工单指令", 100, ms,
        output_summary={"dispatched_count": dispatch_res["dispatched_count"], "work_order_no": dispatch_res.get("work_order_no")},
        extra_task_updates={"selected_plan": chosen, "confirmation": conf, "dispatch_result": dispatch_res},
    )
    return {"selected_plan": chosen, "dispatch_result": dispatch_res, "status": "completed"}


async def exception_handler(state: MaintenanceState) -> MaintenanceState:
    task_id = state["task_id"]
    errs = state.get("validation_errors") or ["未知规则校验异常"]
    metrics_registry.inc_agent_event("workflow_failed")
    metrics_registry.push_alert("agent_workflow_error", "high", f"Agent 任务 {task_id} 校验失败: {errs}")
    await _record_node_step(
        task_id, "exception_handler", "exception_handler", "failed",
        f"流程因硬约束校验失败终止：{'; '.join(errs)}", 100, 5,
        error_msg="; ".join(errs),
        output_summary={"errors": errs},
    )
    return {"status": "failed"}


# ============================================================
# 异常重排入口节点 (Section 4.3 & 4.9: monitor_exception → impact_analysis → replan → plan_scoring)
# ============================================================
async def monitor_exception(state: MaintenanceState) -> MaintenanceState:
    t0 = time.perf_counter()
    task_id = state["task_id"]
    events = state.get("exception_events") or []
    latest = events[-1] if events else {"event_type": "突发异常", "description": "触发异常重排"}
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "monitor_exception", "exception_monitor", "replanning",
        f"捕获异常事件【{latest.get('event_type')}】：{latest.get('description')}", 20, ms,
    )
    return {"status": "replanning"}


async def impact_analysis(state: MaintenanceState) -> MaintenanceState:
    t0 = time.perf_counter()
    task_id = state["task_id"]
    replan_cnt = int(state.get("replan_count", 0))
    max_replan = int((state.get("hard_constraints") or {}).get("max_replan_count", get_settings().MAX_REPLAN_COUNT))

    if replan_cnt >= max_replan:
        err = f"已达到最大重排次数上限 ({max_replan} 次)，熔断防止死循环，请人工接管"
        metrics_registry.push_alert("replan_loop_guard", "critical", err, {"task_id": task_id})
        await _record_node_step(task_id, "impact_analysis", "impact_analyzer", "failed", err, 100, 5, error_msg=err)
        return {"validation_errors": [err], "status": "failed"}

    # Lock completed/in-progress subtasks per Section 4.9
    prev_plan = state.get("selected_plan") or {}
    prev_assignments = prev_plan.get("assignments") or []
    locked = [a for a in prev_assignments if a.get("is_locked")]
    unlocked = [a for a in prev_assignments if not a.get("is_locked")]
    impact = {
        "locked_count": len(locked),
        "mutable_count": len(unlocked),
        "strategy": "local_repair_first",
        "replan_attempt": replan_cnt + 1,
    }
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "impact_analysis", "impact_analyzer", "replanning",
        f"影响分析完成：锁定已执行子任务 {len(locked)} 项，待局部重排 {len(unlocked)} 项（第 {replan_cnt + 1}/{max_replan} 次）",
        45, ms,
        output_summary=impact,
    )
    return {"impact_analysis": impact, "validation_errors": []}


async def replan_node(state: MaintenanceState) -> MaintenanceState:
    t0 = time.perf_counter()
    task_id = state["task_id"]
    events = state.get("exception_events") or []
    latest = events[-1] if events else {}
    unavail = set(latest.get("unavailable_user_ids") or [])

    users = [u for u in (state.get("users") or []) if u["id"] not in unavail]
    if not users:
        # Global fallback: pull all active users from DB
        async with database.AsyncSessionLocal() as db:
            rows = (await db.execute(select(User).where(User.is_active == True))).scalars().all()  # noqa: E712
            users = [
                {"id": u.id, "username": u.username, "real_name": u.real_name, "station_id": u.station_id, "skills": u.skills or [], "shift_status": "on_duty", "is_active": True}
                for u in rows
                if u.id not in unavail
            ]

    prev_plan = state.get("selected_plan") or {}
    locked = [a for a in (prev_plan.get("assignments") or []) if a.get("is_locked")]
    hc = state.get("hard_constraints") or {"order_type": "巡视", "inspect_frequency": "日", "inspect_cycle_count": 1, "inspect_count": 1, "max_daily_subtasks_per_staff": 8}

    solved = hybrid_solver.solve_candidate_plans(
        stations=state.get("assets") or [],
        staff=users,
        order_type=hc.get("order_type", "巡视"),
        inspect_frequency=hc.get("inspect_frequency", "日"),
        inspect_cycle_count=int(hc.get("inspect_cycle_count", 1)),
        inspect_count=int(hc.get("inspect_count", 1)),
        hard_constraints=hc,
        locked_subtasks=locked,
    )
    new_cnt = int(state.get("replan_count", 0)) + 1
    ms = int((time.perf_counter() - t0) * 1000)
    metrics_registry.inc_agent_event("workflow_replanned")
    await _record_node_step(
        task_id, "replan", "replan_solver", "replanning",
        f"局部优先重排完成（第 {new_cnt} 次），生成 {len(solved['scored_plans'])} 套修复方案", 70, ms,
        extra_task_updates={"replan_count": new_cnt, "candidate_plans": solved["candidate_plans"], "scored_plans": solved["scored_plans"]},
    )
    return {
        "users": users,
        "replan_count": new_cnt,
        "candidate_plans": solved["candidate_plans"],
        "scored_plans": solved["scored_plans"],
    }


async def plan_scoring(state: MaintenanceState) -> MaintenanceState:
    t0 = time.perf_counter()
    task_id = state["task_id"]
    scored = state.get("scored_plans") or []
    top = scored[0] if scored else {}
    explanation = (
        f"【异常重排修复说明（第 {state.get('replan_count', 1)} 次）】已严格锁定所有已执行任务，"
        f"局部重算后推荐【{top.get('plan_name', '方案A')}】（总分 {top.get('scores', {}).get('total_score', 90)} 分），"
        f"新负荷分布：{top.get('staff_workload', {})}，请确认后重新幂等下发。"
    )
    ms = int((time.perf_counter() - t0) * 1000)
    await _record_node_step(
        task_id, "plan_scoring", "plan_scorer", "replanning",
        f"重排方案评分完成，推荐 {top.get('plan_name', '方案A')}，进入人工确认", 82, ms,
        extra_task_updates={"selected_plan": top, "plan_explanation": explanation},
    )
    return {"selected_plan": top, "plan_explanation": explanation}


def build_maintenance_graph(checkpointer):
    """严格对齐技术方案 4.3 & 5.5 正常流程 LangGraph 状态机。"""
    builder = StateGraph(MaintenanceState)
    builder.add_node("load_task", load_task)
    builder.add_node("data_perception", data_perception)
    builder.add_node("constraint_parse", constraint_parse)
    builder.add_node("rule_validation", rule_validation)
    builder.add_node("work_order_generation", work_order_generation)
    builder.add_node("relax_constraints", relax_constraints)
    builder.add_node("task_scheduling", task_scheduling)
    builder.add_node("inspection_processing", inspection_processing)
    builder.add_node("fault_diagnosis", fault_diagnosis)
    builder.add_node("report_generation", report_generation)
    builder.add_node("human_confirmation", human_confirmation)
    builder.add_node("dispatch_execution", dispatch_execution)
    builder.add_node("exception_handler", exception_handler)

    builder.add_edge(START, "load_task")
    builder.add_edge("load_task", "data_perception")
    builder.add_edge("data_perception", "constraint_parse")
    builder.add_edge("constraint_parse", "rule_validation")
    builder.add_conditional_edges(
        "rule_validation",
        lambda s: "exception_handler" if s.get("validation_errors") else "work_order_generation",
        {"exception_handler": "exception_handler", "work_order_generation": "work_order_generation"},
    )
    builder.add_conditional_edges(
        "work_order_generation",
        lambda s: "task_scheduling" if s.get("candidate_plans") else (
            "exception_handler" if int(s.get("relax_attempt", 0)) >= 2 else "relax_constraints"
        ),
        {
            "task_scheduling": "task_scheduling",
            "relax_constraints": "relax_constraints",
            "exception_handler": "exception_handler",
        },
    )
    builder.add_edge("relax_constraints", "work_order_generation")
    builder.add_edge("task_scheduling", "inspection_processing")
    builder.add_edge("inspection_processing", "fault_diagnosis")
    builder.add_edge("fault_diagnosis", "report_generation")
    builder.add_edge("report_generation", "human_confirmation")
    builder.add_conditional_edges(
        "human_confirmation",
        lambda s: "dispatch_execution" if (s.get("confirmation") or {}).get("approved") else "report_generation",
        {"dispatch_execution": "dispatch_execution", "report_generation": "report_generation"},
    )
    builder.add_edge("dispatch_execution", END)
    builder.add_edge("exception_handler", END)
    return builder.compile(checkpointer=checkpointer)


def build_replan_graph(checkpointer):
    """严格对齐技术方案 4.3 异常重排入口状态机：
    monitor_exception → impact_analysis → replan → plan_scoring → human_confirmation → dispatch_execution
    """
    rb = StateGraph(MaintenanceState)
    rb.add_node("monitor_exception", monitor_exception)
    rb.add_node("impact_analysis", impact_analysis)
    rb.add_node("replan", replan_node)
    rb.add_node("plan_scoring", plan_scoring)
    rb.add_node("human_confirmation", human_confirmation)
    rb.add_node("dispatch_execution", dispatch_execution)
    rb.add_node("exception_handler", exception_handler)

    rb.add_edge(START, "monitor_exception")
    rb.add_edge("monitor_exception", "impact_analysis")
    rb.add_conditional_edges(
        "impact_analysis",
        lambda s: "exception_handler" if s.get("validation_errors") else "replan",
        {"exception_handler": "exception_handler", "replan": "replan"},
    )
    rb.add_edge("replan", "plan_scoring")
    rb.add_edge("plan_scoring", "human_confirmation")
    rb.add_conditional_edges(
        "human_confirmation",
        lambda s: "dispatch_execution" if (s.get("confirmation") or {}).get("approved") else "plan_scoring",
        {"dispatch_execution": "dispatch_execution", "plan_scoring": "plan_scoring"},
    )
    rb.add_edge("dispatch_execution", END)
    rb.add_edge("exception_handler", END)
    return rb.compile(checkpointer=checkpointer)


class MaintenanceWorkflowRunner:
    def __init__(self) -> None:
        self._ckpt_mgr = PersistentCheckpointerManager()
        self._compiled_saver: Any = None
        self.main_graph: Any = None
        self.replan_graph: Any = None
        self._active_mode: dict[str, str] = {}  # task_id -> "main" | "replan"
        self._active_thread: dict[str, str] = {}

    async def _ensure_graphs(self) -> tuple[Any, Any]:
        saver = await self._ckpt_mgr.get_saver()
        if saver is not self._compiled_saver or self.main_graph is None or self.replan_graph is None:
            self.main_graph = build_maintenance_graph(saver)
            self.replan_graph = build_replan_graph(saver)
            self._compiled_saver = saver
        return self.main_graph, self.replan_graph

    async def close(self) -> None:
        await self._ckpt_mgr.close()
        self._compiled_saver = None
        self.main_graph = None
        self.replan_graph = None

    def checkpointer_status(self) -> dict[str, Any]:
        return self._ckpt_mgr.status()

    async def start_workflow(self, task_id: str) -> dict[str, Any]:
        main_graph, _ = await self._ensure_graphs()
        self._active_mode[task_id] = "main"
        thread_id = f"main-{task_id}"
        self._active_thread[task_id] = thread_id
        config = {"configurable": {"thread_id": thread_id}}
        result = await main_graph.ainvoke({"task_id": task_id, "status": "created"}, config=config)
        return result

    async def _resolve_resume_candidates(self, task_id: str) -> list[tuple[str, str]]:
        """Build ordered `(mode, thread_id)` candidates so resume works natively even after server restart."""
        candidates: list[tuple[str, str]] = []
        if task_id in self._active_thread:
            candidates.append((self._active_mode.get(task_id, "main"), self._active_thread[task_id]))

        async with database.AsyncSessionLocal() as db:
            task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
            if task and int(task.replan_count or 0) > 0:
                replan_tid = f"replan-{task_id}-{int(task.replan_count)}"
                if ("replan", replan_tid) not in candidates:
                    candidates.append(("replan", replan_tid))
                # Also check replan_count + 1 in case interrupt occurred before replan_count flushed
                replan_tid_next = f"replan-{task_id}-{int(task.replan_count) + 1}"
                if ("replan", replan_tid_next) not in candidates:
                    candidates.append(("replan", replan_tid_next))

        main_tid = f"main-{task_id}"
        if ("main", main_tid) not in candidates:
            candidates.append(("main", main_tid))
        return candidates

    async def confirm_workflow(self, task_id: str, confirmation: dict[str, Any]) -> dict[str, Any]:
        main_graph, replan_graph = await self._ensure_graphs()

        # 1. Native LangGraph resume from durable disk/Postgres Checkpointer (survives process restart!)
        for mode, thread_id in await self._resolve_resume_candidates(task_id):
            graph = replan_graph if mode == "replan" else main_graph
            config = {"configurable": {"thread_id": thread_id}}
            try:
                snapshot = await graph.aget_state(config)
                has_pending = bool(snapshot and (snapshot.next or snapshot.tasks))
                if not has_pending:
                    continue
                result = await graph.ainvoke(Command(resume=confirmation), config=config)
                if result and result.get("dispatch_result"):
                    result["dispatch_result"]["resumed_via"] = "persistent_checkpointer"
                    result["dispatch_result"]["checkpointer_backend"] = self._ckpt_mgr.status().get("backend")
                    result["dispatch_result"]["thread_id"] = thread_id
                    return result
                if result and not confirmation.get("approved"):
                    return result
            except Exception:
                continue

        # 2. Secondary safety net: dispatch from business DB snapshot if checkpoint was purged
        async with database.AsyncSessionLocal() as db:
            task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
            if not task:
                raise ValueError("排班任务不存在")
            scored = task.scored_plans or []
            payload = task.input_payload or {}
        dispatch_res = await _execute_plan_dispatch_db(
            task_id=task_id,
            conf=confirmation,
            scored_plans=scored,
            fallback_order_type=payload.get("order_type", "巡视"),
            fallback_project_id=task.project_id or "",
        )
        dispatch_res["resumed_via"] = "db_snapshot_fallback"
        return {"status": "completed", "dispatch_result": dispatch_res}

    async def trigger_replan(self, task_id: str, event: dict[str, Any]) -> dict[str, Any]:
        _, replan_graph = await self._ensure_graphs()
        # Hydrate prior state from DB snapshot so replan works even after restart
        async with database.AsyncSessionLocal() as db:
            task = (await db.execute(select(AIAgentTask).where(AIAgentTask.id == task_id))).scalar_one_or_none()
            stations = (await db.execute(select(Station).limit(4))).scalars().all()
            users = (await db.execute(select(User).where(User.is_active == True))).scalars().all()  # noqa: E712
            if not task:
                raise ValueError("Agent 任务不存在")

            exc_row = AIExceptionEvent(
                task_id=task.id,
                event_type=event.get("event_type", "人员缺勤"),
                severity=event.get("severity", "high"),
                source="auto_monitor" if event.get("auto_triggered") else "manual_trigger",
                description=event.get("description", ""),
                replan_triggered=True,
                status="processing",
            )
            db.add(exc_row)
            await db.commit()

            seed_state: MaintenanceState = {
                "task_id": task.id,
                "tenant_id": task.tenant_id,
                "project_id": task.project_id or "",
                "station_id": task.station_id or "",
                "schedule_date": task.schedule_date or str(date.today()),
                "time_window": task.time_window or "08:00-18:00",
                "status": "replanning",
                "rule_version": task.rule_version,
                "replan_count": task.replan_count,
                "hard_constraints": {
                    "order_type": (task.input_payload or {}).get("order_type", "巡视"),
                    "inspect_frequency": (task.input_payload or {}).get("inspect_frequency", "日"),
                    "inspect_cycle_count": int((task.input_payload or {}).get("inspect_cycle_count", 1)),
                    "inspect_count": int((task.input_payload or {}).get("inspect_count", 1)),
                    "max_daily_subtasks_per_staff": 8,
                    "max_replan_count": get_settings().MAX_REPLAN_COUNT,
                },
                "assets": [
                    {"id": s.id, "project_id": s.project_id, "station_name": s.station_name, "latitude": s.latitude, "longitude": s.longitude, "terrain_type": s.terrain_type}
                    for s in stations
                ],
                "users": [
                    {"id": u.id, "username": u.username, "real_name": u.real_name, "station_id": u.station_id, "skills": u.skills or [], "shift_status": u.shift_status, "is_active": u.is_active}
                    for u in users
                ],
                "selected_plan": task.selected_plan or {},
                "exception_events": [event],
            }

        self._active_mode[task_id] = "replan"
        replan_thread = f"replan-{task_id}-{seed_state['replan_count'] + 1}"
        self._active_thread[task_id] = replan_thread
        config = {"configurable": {"thread_id": replan_thread}}
        result = await replan_graph.ainvoke(seed_state, config=config)
        return result


workflow_runner = MaintenanceWorkflowRunner()
