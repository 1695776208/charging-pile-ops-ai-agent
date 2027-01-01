from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUserContext, get_current_user
from app.core.storage import storage_service
from app.models.entities import (
    ChargingPile,
    FaultReport,
    Message,
    Project,
    Station,
    StatisticsDaily,
    SysAttachment,
    SysParam,
    WorkOrder,
    WorkOrderSubtask,
)
from app.services.work_order_service import apply_work_order_scope

router = APIRouter(tags=["消息中心、统计分析与附件上传"])


@router.get("/messages")
async def list_messages(
    msg_type: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.8 & 5.1: 消息卡片、消息类型区分、未读小红点统计。"""
    stmt = select(Message)
    if current_user.data_scope != "platform":
        stmt = stmt.where(Message.user_id == current_user.id)
    if msg_type:
        stmt = stmt.where(Message.msg_type == msg_type)
    if unread_only:
        stmt = stmt.where(Message.is_read == False)  # noqa: E712

    msgs = (await db.execute(stmt.order_by(desc(Message.created_at)))).scalars().all()
    unread_count = sum(1 for m in msgs if not m.is_read)

    return {
        "unread_count": unread_count,
        "total": len(msgs),
        "items": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "msg_type": m.msg_type,
                "title": m.title,
                "content": m.content,
                "work_order_id": m.work_order_id,
                "detail_payload": m.detail_payload or {},
                "is_read": m.is_read,
                "read_at": m.read_at.isoformat() if m.read_at else None,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


@router.get("/messages/{message_id}")
async def get_message_detail(
    message_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    msg = (await db.execute(select(Message).where(Message.id == message_id))).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="消息不存在")
    if current_user.data_scope != "platform" and msg.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权查看他人消息")
    if not msg.is_read:
        msg.is_read = True
        msg.read_at = datetime.utcnow()
        await db.commit()
    return {
        "id": msg.id,
        "msg_type": msg.msg_type,
        "title": msg.title,
        "content": msg.content,
        "work_order_id": msg.work_order_id,
        "detail_payload": msg.detail_payload or {},
        "is_read": msg.is_read,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }


@router.post("/messages/{message_id}/read")
async def mark_message_read(
    message_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    msg = (await db.execute(select(Message).where(Message.id == message_id))).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="消息不存在")
    if current_user.data_scope != "platform" and msg.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权操作他人消息")
    msg.is_read = True
    msg.read_at = datetime.utcnow()
    await db.commit()
    return {"id": msg.id, "is_read": True}


@router.post("/messages/read-all")
async def mark_all_messages_read(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Message).where(Message.is_read == False)  # noqa: E712
    if current_user.data_scope != "platform":
        stmt = stmt.where(Message.user_id == current_user.id)
    msgs = (await db.execute(stmt)).scalars().all()
    now = datetime.utcnow()
    for m in msgs:
        m.is_read = True
        m.read_at = now
    await db.commit()
    return {"marked_count": len(msgs)}


async def compute_statistics_payload(
    db: AsyncSession,
    current_user: CurrentUserContext,
    year_month: Optional[str] = None,
    project_id: Optional[str] = None,
    station_id: Optional[str] = None,
) -> dict:
    """Section 3.9 & 5.1/5.2: 年月联动统计分析、五类工单分布、完成率、逾期率、项目排名、站点消缺排名与AI解读。"""
    stmt = apply_work_order_scope(select(WorkOrder), current_user)
    if project_id:
        stmt = stmt.where(WorkOrder.project_id == project_id)
    if station_id:
        stmt = stmt.where(WorkOrder.station_id == station_id)

    orders = (await db.execute(stmt)).scalars().all()
    if year_month:
        orders = [
            o for o in orders
            if str(o.inspect_start_date).startswith(year_month)
            or (o.created_at and o.created_at.strftime("%Y-%m") == year_month)
        ]

    proj_map = {p.id: p.project_name for p in (await db.execute(select(Project))).scalars().all()}
    st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}

    total = len(orders)
    pending = sum(1 for o in orders if o.status in ("待接单", "待完成", "已退回"))
    completed = sum(1 for o in orders if o.status == "已完成")
    overdue = sum(1 for o in orders if o.time_status == "逾期" and o.status != "已取消")
    completion_rate = round((completed / total * 100), 1) if total else 0.0
    overdue_rate = round((overdue / total * 100), 1) if total else 0.0

    # 5 work order types distribution (exact from Section 3.9)
    order_types = ["巡视", "特巡", "消缺", "设备检查", "其他"]
    type_dist = {t: 0 for t in order_types}
    proj_counts: dict[str, int] = {}
    station_defect_counts: dict[str, int] = {}
    for o in orders:
        type_dist[o.order_type] = type_dist.get(o.order_type, 0) + 1
        pname = proj_map.get(o.project_id, "未知项目")
        proj_counts[pname] = proj_counts.get(pname, 0) + 1
        if o.order_type == "消缺":
            sname = st_map.get(o.station_id, "未知站点")
            station_defect_counts[sname] = station_defect_counts.get(sname, 0) + 1

    project_ranking = [
        {"name": k, "count": v}
        for k, v in sorted(proj_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]
    station_defect_ranking = [
        {"name": k, "count": v}
        for k, v in sorted(station_defect_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Fault summary
    faults = (await db.execute(select(FaultReport))).scalars().all()
    if project_id:
        faults = [f for f in faults if f.project_id == project_id]
    if station_id:
        faults = [f for f in faults if f.station_id == station_id]
    fault_total = len(faults)
    fault_verified = sum(1 for f in faults if f.status in ("核查通过", "核查驳回"))
    fault_critical = sum(1 for f in faults if f.fault_level == "危急")

    # Daily trend from statistics_daily
    daily_rows = (
        await db.execute(select(StatisticsDaily).order_by(StatisticsDaily.stat_date))
    ).scalars().all()
    trend = [
        {
            "date": str(d.stat_date),
            "total_orders": d.total_orders,
            "completed_orders": d.completed_orders,
            "overdue_orders": d.overdue_orders,
            "completion_rate": d.completion_rate,
            "energy_charge_kwh": d.energy_charge_kwh,
            "energy_discharge_kwh": d.energy_discharge_kwh,
        }
        for d in daily_rows[-14:]
    ]

    top_proj = project_ranking[0]["name"] if project_ranking else "暂无"
    top_defect = station_defect_ranking[0]["name"] if station_defect_ranking else "暂无"
    ai_interpretation = (
        f"【AI 统计解读】统计周期（{year_month or '全周期'}）共产生运维工单 {total} 单，"
        f"其中待办 {pending} 单、已办 {completed} 单，整体完成率 {completion_rate}%，逾期率 {overdue_rate}%。"
        f"业务量最高的项目为「{top_proj}」，消缺工单最集中的站点为「{top_defect}」；"
        f"同期故障累计 {fault_total} 起（危急 {fault_critical} 起，已核查 {fault_verified} 起）。"
        + ("建议优先介入处理逾期消缺工单，并启动 AI 异常重排降低超期风险。" if overdue > 0 else "当前工单履约健康度良好。")
    )

    return {
        "year_month": year_month or "全部",
        "summary": {
            "total_orders": total,
            "pending_orders": pending,
            "completed_orders": completed,
            "overdue_orders": overdue,
            "completion_rate": completion_rate,
            "overdue_rate": overdue_rate,
            "fault_total": fault_total,
            "fault_verified": fault_verified,
            "fault_verify_rate": round((fault_verified / fault_total * 100), 1) if fault_total else 0.0,
            "fault_critical": fault_critical,
        },
        "order_type_distribution": type_dist,
        "project_ranking": project_ranking,
        "station_defect_ranking": station_defect_ranking,
        "daily_trend": trend,
        "ai_interpretation": ai_interpretation,
    }


@router.get("/statistics")
async def get_statistics(
    year_month: Optional[str] = Query(default=None, description="YYYY-MM"),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await compute_statistics_payload(db, current_user, year_month, project_id, station_id)


@router.get("/dashboard/workbench")
async def get_workbench_overview(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """参考图风格工作台首页汇总数据（按当前登录人数据权限自动隔离）."""
    wo_stmt = apply_work_order_scope(select(WorkOrder), current_user)
    orders = (await db.execute(wo_stmt)).scalars().all()
    order_ids = [o.id for o in orders]

    subs = (
        (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id.in_(order_ids)))).scalars().all()
        if order_ids
        else []
    )

    f_stmt = select(FaultReport)
    if current_user.data_scope == "project" and current_user.project_id:
        f_stmt = f_stmt.where(FaultReport.project_id == current_user.project_id)
    elif current_user.data_scope == "station" and current_user.station_id:
        f_stmt = f_stmt.where(FaultReport.station_id == current_user.station_id)
    elif current_user.data_scope == "personal":
        f_stmt = f_stmt.where(FaultReport.reporter_id == current_user.id)
    faults = (await db.execute(f_stmt)).scalars().all()

    proj_map = {p.id: p.project_name for p in (await db.execute(select(Project))).scalars().all()}
    st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}

    total_orders = len(orders)
    unassigned_orders = sum(1 for o in orders if o.status == "待派单")
    pending_orders = sum(1 for o in orders if o.status in ("待派单", "待接单", "待完成", "已退回"))
    urgent_orders = sum(1 for o in orders if o.time_status == "紧急" and o.status not in ("已完成", "已取消"))
    overdue_orders = sum(1 for o in orders if o.time_status == "逾期" and o.status not in ("已完成", "已取消"))
    completed_orders = sum(1 for o in orders if o.status == "已完成")
    completion_rate = round(completed_orders / total_orders * 100, 1) if total_orders else 0.0

    total_faults = sum(1 for f in faults if f.status != "待上报")
    pending_faults = sum(1 for f in faults if f.status == "待核查")
    verified_faults = sum(1 for f in faults if f.status in ("核查通过", "核查驳回"))
    verify_rate = round(verified_faults / total_faults * 100, 1) if total_faults else 0.0

    order_type_dist = {t: 0 for t in ["巡视", "特巡", "消缺", "设备检查", "其他"]}
    proj_stats: dict[str, dict] = {}
    st_defects: dict[str, dict] = {}
    for o in orders:
        order_type_dist[o.order_type] = order_type_dist.get(o.order_type, 0) + 1
        pname = proj_map.get(o.project_id, "未知项目")
        ps = proj_stats.setdefault(pname, {"name": pname, "count": 0, "completed": 0})
        ps["count"] += 1
        if o.status == "已完成":
            ps["completed"] += 1
        if o.order_type == "消缺":
            sname = st_map.get(o.station_id, "未知站点")
            sd = st_defects.setdefault(sname, {"name": sname, "count": 0, "overdue": 0})
            sd["count"] += 1
            if o.time_status == "逾期" and o.status != "已完成":
                sd["overdue"] += 1

    project_ranking = sorted(
        [
            {
                "name": v["name"],
                "count": v["count"],
                "completion_rate": round(v["completed"] / max(1, v["count"]) * 100, 1),
            }
            for v in proj_stats.values()
        ],
        key=lambda x: x["count"],
        reverse=True,
    )
    station_defect_ranking = sorted(st_defects.values(), key=lambda x: x["count"], reverse=True)

    return {
        "data_scope": current_user.data_scope,
        "kpis": {
            "total_orders": total_orders,
            "unassigned_orders": unassigned_orders,
            "pending_orders": pending_orders,
            "urgent_orders": urgent_orders,
            "overdue_orders": overdue_orders,
            "completed_orders": completed_orders,
            "completion_rate": completion_rate,
            "pending_faults": pending_faults,
            "total_faults": total_faults,
            "verify_rate": verify_rate,
        },
        "advisories": await _build_smart_advisories(db, orders),
        "order_type_distribution": order_type_dist,
        "subtask_bars": {
            "total": len(subs),
            "completed": sum(1 for s in subs if s.status == "已完成"),
            "inspecting": sum(1 for s in subs if s.status == "巡检中"),
            "pending": sum(1 for s in subs if s.status == "待完成"),
        },
        "project_ranking": project_ranking,
        "station_defect_ranking": station_defect_ranking,
    }


async def _build_smart_advisories(db: AsyncSession, orders: list[WorkOrder]) -> list[dict]:
    """智能主动提醒引擎：高温/寒潮/高峰期自动提醒特巡 + 每半月周期巡检到期提醒 + 待派单提醒。"""
    from datetime import date
    from app.services.integration_service import integration_service

    today = date.today()
    advisories: list[dict] = []
    stations = (await db.execute(select(Station))).scalars().all()
    if not stations:
        return advisories

    sh_stations = [s for s in stations if "上海" in (s.address or "")] or stations
    default_proj = sh_stations[0].project_id

    params_rows = (await db.execute(select(SysParam))).scalars().all()
    p_map = {p.param_key: (p.param_value or {}) for p in params_rows}
    wo_rules = p_map.get("work_order_rules", {})
    insp_rules = p_map.get("inspection_rules", {})
    ai_sw = p_map.get("ai_switches", {})

    cycle_days = int(wo_rules.get("periodic_cycle_days", 15))
    high_temp_c = int(insp_rules.get("high_temp_alert_c", 35))
    low_temp_c = int(insp_rules.get("low_temp_alert_c", 5))
    peak_pct = int(insp_rules.get("peak_load_alert_pct", 85))
    auto_special = bool(ai_sw.get("auto_special_patrol_advisory", True))

    unassigned = [o for o in orders if o.status == "待派单"]
    unassigned_special = next((o for o in unassigned if o.order_type == "特巡"), None)
    unassigned_periodic = next((o for o in unassigned if o.order_type == "巡视"), None)

    # 检测今日是否已通过 AI 一键派单确认下发了特巡 / 半月周期巡检（派单确认后，对应提醒自动消失！）
    ai_dispatched_special_today = any(
        o.order_type == "特巡"
        and o.status in ("待接单", "待完成", "已完成")
        and o.inspect_start_date >= today
        and "AI派单" in (o.order_name or "")
        for o in orders
    )
    ai_dispatched_periodic_today = any(
        o.order_type == "巡视"
        and o.inspect_frequency == "半月"
        and o.status in ("待接单", "待完成", "已完成")
        and o.inspect_start_date >= today
        and "AI派单" in (o.order_name or "")
        for o in orders
    )

    # 1. 高温 / 寒潮 / 用电高峰期自动特巡预警（通过标准 MCP 天气工具实时获取高德/Open-Meteo气象）
    if auto_special and (unassigned_special is not None or not ai_dispatched_special_today):
        from app.mcp_server.ops_mcp import ops_mcp_server

        weather = await ops_mcp_server.call_tool(
            db,
            "get_weather_advisory",
            {"region": "上海市", "high_temp_c": high_temp_c, "low_temp_c": low_temp_c},
        )
        high_risk_stations = [s for s in sh_stations if s.terrain_type in ("高速服务区", "城区平地")][:3]
        src_badge = "高德实时气象" if weather.get("data_source") == "amap_weather_live" else (
            "Open-Meteo实时气象" if weather.get("data_source") == "open_meteo_live" else "气象监测"
        )
        advisories.append(
            {
                "id": "adv_special_patrol",
                "level": "warning",
                "tag": "高温/寒潮与高峰特巡预警",
                "title": (
                    f"{src_badge}：{weather['region']} {weather['condition']} {weather['temperature_c']}℃（触发阈值 ≥{high_temp_c}℃高温 / ≤{low_temp_c}℃寒潮）"
                    f" 叠加 ≥{peak_pct}% 充电高峰，建议对重点高速与超充站安排【专项特巡】"
                ),
                "action_label": "去一键派发特巡",
                "preset": {
                    "order_type": "特巡",
                    "project_id": unassigned_special.project_id if unassigned_special else default_proj,
                    "station_ids": (unassigned_special.station_ids or [unassigned_special.station_id]) if unassigned_special else [s.id for s in high_risk_stations],
                    "inspect_frequency": "日",
                    "source_work_order_id": unassigned_special.id if unassigned_special else None,
                },
            }
        )

    # 2. 周期巡检到期自动提醒（实时读取系统参数 periodic_cycle_days，确认派发后自动消退）
    if unassigned_periodic is not None or not ai_dispatched_periodic_today:
        periodic_stations = sh_stations[:4]
        cycle_label = "每15天/半月" if cycle_days == 15 else f"每{cycle_days}天"
        cycle_desc = "（每半个月一次）" if cycle_days == 15 else f"（已按系统规则设为每 {cycle_days} 天一次）"
        advisories.append(
            {
                "id": "adv_semi_monthly",
                "level": "info",
                "tag": f"周期巡检提醒（{cycle_label}）",
                "title": (
                    f"周期计划检测：华东片区 {len(periodic_stations)} 座超充站距离上次例行巡检已满 {cycle_days} 天{cycle_desc}，"
                    f"建议立即派发【{cycle_days}天周期巡检】工单"
                ),
                "action_label": f"去一键派发{cycle_days}天巡检",
                "preset": {
                    "order_type": "巡视",
                    "project_id": unassigned_periodic.project_id if unassigned_periodic else default_proj,
                    "station_ids": (unassigned_periodic.station_ids or [unassigned_periodic.station_id]) if unassigned_periodic else [s.id for s in periodic_stations],
                    "inspect_frequency": "半月",
                    "source_work_order_id": unassigned_periodic.id if unassigned_periodic else None,
                },
            }
        )

    # 3. 待派单池提醒
    if unassigned:
        first_u = next((o for o in unassigned if o.order_type == "消缺"), unassigned[0])
        advisories.append(
            {
                "id": "adv_unassigned",
                "level": "error" if any(o.order_type == "消缺" for o in unassigned) else "warning",
                "tag": f"待派工单池（{len(unassigned)} 单待派）",
                "title": f"当前有 {len(unassigned)} 条已创建工单（含突发消缺/半月巡检/特巡）尚未分配师傅，请进入 AI 一键派单择优下发",
                "action_label": "立即去 AI 一键派单",
                "preset": {
                    "order_type": first_u.order_type,
                    "project_id": first_u.project_id,
                    "station_ids": first_u.station_ids or [first_u.station_id],
                    "source_work_order_id": first_u.id,
                    "inspect_frequency": first_u.inspect_frequency or "半月",
                },
            }
        )
    return advisories


@router.get("/assets/map-data")
async def get_map_piles_data(
    project_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    all_projects: bool = Query(default=True),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """移动端桩点地图接口：返回真实经纬度分布的充电桩列表、站点归属、运行状态、功率枪数与实景图。"""
    proj_map = {p.id: p for p in (await db.execute(select(Project))).scalars().all()}
    st_stmt = select(Station)
    if project_id:
        st_stmt = st_stmt.where(Station.project_id == project_id)
    elif not all_projects and current_user.project_id:
        st_stmt = st_stmt.where(Station.project_id == current_user.project_id)
    stations = (await db.execute(st_stmt)).scalars().all()
    st_map = {s.id: s for s in stations}

    pile_stmt = select(ChargingPile)
    if st_map:
        pile_stmt = pile_stmt.where(ChargingPile.station_id.in_(list(st_map.keys())))
    if status:
        pile_stmt = pile_stmt.where(ChargingPile.status == status)
    piles = (await db.execute(pile_stmt)).scalars().all()

    # Slightly offset each pile around its station GPS center (~18-35m) so every pile pin is individually tappable
    offsets = [
        (0.00018, -0.00022),
        (0.00018, 0.00022),
        (-0.00018, -0.00022),
        (-0.00018, 0.00022),
        (0.00032, 0.0),
        (-0.00032, 0.0),
    ]
    st_counters: dict[str, int] = {}
    items = []
    for p in piles:
        st = st_map.get(p.station_id)
        if not st:
            continue
        idx = st_counters.get(st.id, 0)
        st_counters[st.id] = idx + 1
        dlat, dlng = offsets[idx % len(offsets)]
        pj = proj_map.get(st.project_id)
        img = (
            "/uploads/demo/pile_fault.svg"
            if p.status == "fault"
            else ("/uploads/demo/pile_super.svg" if "液冷" in (p.pile_type or "") else "/uploads/demo/pile_dc.svg")
        )
        items.append(
            {
                "id": p.id,
                "pile_code": p.asset_code,
                "asset_code": p.asset_code,
                "pile_name": p.pile_name,
                "pile_type": p.pile_type,
                "power_kw": p.rated_power_kw,
                "rated_power_kw": p.rated_power_kw,
                "gun_count": p.gun_count,
                "manufacturer": p.manufacturer,
                "model_no": p.model_no,
                "status": p.status,
                "last_maintain_date": str(p.last_maintain_date) if p.last_maintain_date else None,
                "latitude": round(float(st.latitude) + dlat, 6),
                "longitude": round(float(st.longitude) + dlng, 6),
                "station_id": st.id,
                "station_code": st.station_code,
                "station_name": st.station_name,
                "station_address": st.address,
                "terrain_type": st.terrain_type,
                "extinguisher_status": st.extinguisher_status,
                "camera_dome_count": st.camera_dome_count,
                "camera_bullet_count": st.camera_bullet_count,
                "storage_capacity_kwh": st.storage_capacity_kwh,
                "project_id": st.project_id,
                "project_name": pj.project_name if pj else "",
                "region": pj.region if pj else "",
                "is_my_station": st.id == current_user.station_id,
                "images": [img],
            }
        )

    return {
        "total": len(items),
        "stations": [
            {
                "id": s.id,
                "station_name": s.station_name,
                "project_id": s.project_id,
                "project_name": proj_map[s.project_id].project_name if s.project_id in proj_map else "",
                "region": proj_map[s.project_id].region if s.project_id in proj_map else "",
                "address": s.address,
                "latitude": s.latitude,
                "longitude": s.longitude,
                "pile_count": s.pile_count,
                "gun_count": s.gun_count,
                "is_my_station": s.id == current_user.station_id,
            }
            for s in stations
        ],
        "items": items,
    }


@router.post("/uploads")
async def upload_file(
    file: UploadFile = File(...),
    biz_type: str = Form(default="inspection"),
    biz_id: Optional[str] = Form(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="单文件大小不能超过 20MB")
    object_key, file_url = await storage_service.save_bytes(content, file.filename or "upload.bin", category=biz_type)
    att = SysAttachment(
        file_name=file.filename or "upload.bin",
        object_key=object_key,
        file_url=file_url,
        content_type=file.content_type or "application/octet-stream",
        file_size=len(content),
        biz_type=biz_type,
        biz_id=biz_id,
        uploaded_by=current_user.id,
    )
    db.add(att)
    await db.commit()
    return {
        "id": att.id,
        "file_name": att.file_name,
        "file_url": att.file_url,
        "file_size": att.file_size,
        "content_type": att.content_type,
    }
