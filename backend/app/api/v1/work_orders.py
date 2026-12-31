from __future__ import annotations

from datetime import datetime
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import desc, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.observability import record_operation_log
from app.core.security import CurrentUserContext, get_current_user
from app.models.entities import (
    InspectionItem,
    InspectionRecord,
    Project,
    Station,
    User,
    WorkOrder,
    WorkOrderSubtask,
)
from app.schemas.domain import (
    InspectionCreateRequest,
    WorkOrderActionRequest,
    WorkOrderCreateRequest,
)
from app.services.export_service import build_work_order_excel
from app.services.integration_service import haversine_meters
from app.services.work_order_service import (
    apply_work_order_scope,
    calculate_subtask_count,
    create_work_order_with_subtasks,
    push_work_order_message,
    scan_due_and_overdue_orders,
)

router = APIRouter(tags=["工单、作业与巡检管理"])


async def _hydrate_work_orders(db: AsyncSession, orders: list[WorkOrder]) -> list[dict]:
    if not orders:
        return []
    proj_map = {p.id: p for p in (await db.execute(select(Project))).scalars().all()}
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    user_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}

    order_ids = [o.id for o in orders]
    subs = (
        await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id.in_(order_ids)))
    ).scalars().all()
    sub_by_wo: dict[str, list[WorkOrderSubtask]] = {}
    for s in subs:
        sub_by_wo.setdefault(s.work_order_id, []).append(s)

    result = []
    for o in orders:
        st = st_map.get(o.station_id)
        pj = proj_map.get(o.project_id)
        insp = user_map.get(o.inspector_id) if o.inspector_id else None
        wo_subs = sub_by_wo.get(o.id, [])
        done_subs = sum(1 for s in wo_subs if s.status == "已完成")
        result.append(
            {
                "id": o.id,
                "order_no": o.order_no,
                "order_name": o.order_name,
                "order_type": o.order_type,
                "project_id": o.project_id,
                "project_name": pj.project_name if pj else "",
                "station_id": o.station_id,
                "station_ids": o.station_ids or [o.station_id],
                "station_name": st.station_name if st else "",
                "station_address": st.address if st else "",
                "station_lat": st.latitude if st else None,
                "station_lng": st.longitude if st else None,
                "status": o.status,
                "time_status": o.time_status,
                "inspector_id": o.inspector_id,
                "inspector_name": insp.real_name if insp else "未指派",
                "inspect_start_date": str(o.inspect_start_date),
                "inspect_end_date": str(o.inspect_end_date),
                "inspect_frequency": o.inspect_frequency,
                "inspect_cycle_count": o.inspect_cycle_count,
                "inspect_count": o.inspect_count,
                "subtask_total": len(wo_subs),
                "subtask_completed": done_subs,
                "remark": o.remark or "",
                "reject_reason": o.reject_reason or "",
                "cancel_reason": o.cancel_reason or "",
                "rule_version": o.rule_version,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
        )
    return result


@router.get("/work-orders")
async def list_work_orders(
    keyword: Optional[str] = Query(default=None, description="模糊搜索工单编号/工单名称/站点名称"),
    order_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    time_status: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None, ge=1, le=200, description="可选分页大小；配合 cursor 启用 O(log N) 游标分页"),
    cursor: Optional[str] = Query(default=None, description="游标令牌：<created_at_iso>|<id>"),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    base_stmt = apply_work_order_scope(select(WorkOrder), current_user)
    if order_type:
        base_stmt = base_stmt.where(WorkOrder.order_type == order_type)
    if status:
        base_stmt = base_stmt.where(WorkOrder.status == status)
    if time_status:
        base_stmt = base_stmt.where(WorkOrder.time_status == time_status)
    if project_id:
        base_stmt = base_stmt.where(WorkOrder.project_id == project_id)
    if station_id:
        base_stmt = base_stmt.where(WorkOrder.station_id == station_id)

    # Keyset / Cursor Pagination path (avoids O(N) deep OFFSET scan on large tables)
    if limit is not None and not keyword:
        paged_stmt = base_stmt
        if cursor:
            try:
                ts_str, cursor_id = cursor.split("|", 1)
                cursor_ts = datetime.fromisoformat(ts_str)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="无效的游标分页参数 cursor") from exc
            paged_stmt = paged_stmt.where(
                tuple_(WorkOrder.created_at, WorkOrder.id) < (cursor_ts, cursor_id)
            )
        rows = (
            await db.execute(
                paged_stmt.order_by(desc(WorkOrder.created_at), desc(WorkOrder.id)).limit(limit + 1)
            )
        ).scalars().all()
        has_more = len(rows) > limit
        page_orders = rows[:limit]
        items = await _hydrate_work_orders(db, page_orders)
        next_cursor = (
            f"{page_orders[-1].created_at.isoformat()}|{page_orders[-1].id}"
            if (has_more and page_orders and page_orders[-1].created_at)
            else None
        )
        return {
            "summary": {
                "total": len(items),
                "unassigned": sum(1 for it in items if it["status"] == "待派单"),
                "pending": sum(1 for it in items if it["status"] in ("待派单", "待接单", "待完成", "已退回")),
                "completed": sum(1 for it in items if it["status"] == "已完成"),
                "overdue": sum(1 for it in items if it["time_status"] == "逾期" and it["status"] not in ("已完成", "已取消")),
                "data_scope": current_user.data_scope,
            },
            "pagination": {
                "mode": "keyset_cursor",
                "limit": limit,
                "has_more": has_more,
                "next_cursor": next_cursor,
            },
            "items": items,
        }

    orders = (await db.execute(base_stmt.order_by(desc(WorkOrder.created_at), desc(WorkOrder.id)))).scalars().all()
    items = await _hydrate_work_orders(db, orders)

    if keyword:
        kw = keyword.strip().lower()
        items = [
            it for it in items
            if kw in it["order_no"].lower()
            or kw in it["order_name"].lower()
            or kw in it["station_name"].lower()
            or kw in it["project_name"].lower()
        ]

    # Section 3.4 工单首页 KPI: 工单总数、待办工单、已办工单
    total = len(items)
    unassigned = sum(1 for it in items if it["status"] == "待派单")
    pending = sum(1 for it in items if it["status"] in ("待派单", "待接单", "待完成", "已退回"))
    completed = sum(1 for it in items if it["status"] == "已完成")
    overdue = sum(1 for it in items if it["time_status"] == "逾期" and it["status"] not in ("已完成", "已取消"))

    return {
        "summary": {
            "total": total,
            "unassigned": unassigned,
            "pending": pending,
            "completed": completed,
            "overdue": overdue,
            "data_scope": current_user.data_scope,
        },
        "pagination": {
            "mode": "full",
            "limit": limit,
            "has_more": False,
            "next_cursor": None,
        },
        "items": items,
    }


@router.post("/work-orders/preview-subtasks")
async def preview_subtask_formula(
    order_type: str = Query(...),
    station_count: int = Query(1, ge=1),
    inspect_cycle_count: int = Query(1, ge=1),
    inspect_frequency: str = Query("日"),
    inspect_count: int = Query(1, ge=1),
    _: CurrentUserContext = Depends(get_current_user),
):
    return calculate_subtask_count(order_type, station_count, inspect_cycle_count, inspect_frequency, inspect_count)


@router.post("/work-orders")
async def create_work_order(
    req: WorkOrderCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if req.inspect_end_date < req.inspect_start_date:
        raise HTTPException(status_code=400, detail="巡检结束日期不能早于开始日期")

    chosen_inspector = None if req.save_as_unassigned else (req.inspector_id or None)
    wo, subtasks, formula = await create_work_order_with_subtasks(
        db,
        order_name=req.order_name,
        order_type=req.order_type,
        project_id=req.project_id,
        station_id=req.station_id,
        station_ids=req.station_ids or [req.station_id],
        inspector_id=chosen_inspector,
        inspect_start_date=req.inspect_start_date,
        inspect_end_date=req.inspect_end_date,
        inspect_frequency=req.inspect_frequency,
        inspect_cycle_count=req.inspect_cycle_count,
        inspect_count=req.inspect_count,
        time_status=req.time_status,
        remark=req.remark,
        source_fault_id=req.source_fault_id,
        created_by=current_user.id,
        operator_name=current_user.real_name,
    )
    await db.commit()
    hydrated = (await _hydrate_work_orders(db, [wo]))[0]
    hydrated["subtask_formula"] = formula
    hydrated["generated_subtasks"] = len(subtasks)
    return hydrated


@router.post("/work-orders/scan-overdue")
async def trigger_overdue_scan(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await scan_due_and_overdue_orders(db)
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action="触发定时任务检测快过期与逾期工单",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        detail=result,
    )
    await db.commit()
    return result


@router.get("/work-orders/{work_order_id}")
async def get_work_order_detail(
    work_order_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = apply_work_order_scope(select(WorkOrder).where(WorkOrder.id == work_order_id), current_user)
    wo = (await db.execute(stmt)).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在或无数据权限查看")

    detail = (await _hydrate_work_orders(db, [wo]))[0]
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    subs = (
        await db.execute(
            select(WorkOrderSubtask)
            .where(WorkOrderSubtask.work_order_id == wo.id)
            .order_by(WorkOrderSubtask.sequence)
        )
    ).scalars().all()
    recs = (
        await db.execute(
            select(InspectionRecord)
            .where(InspectionRecord.work_order_id == wo.id)
            .order_by(desc(InspectionRecord.created_at))
        )
    ).scalars().all()

    detail["subtasks"] = [
        {
            "id": s.id,
            "work_order_id": s.work_order_id,
            "station_id": s.station_id,
            "station_name": st_map[s.station_id].station_name if s.station_id in st_map else "",
            "sequence": s.sequence,
            "plan_date": str(s.plan_date),
            "status": s.status,
            "is_locked": s.is_locked,
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        for s in subs
    ]
    detail["inspections"] = [
        {
            "id": r.id,
            "subtask_id": r.subtask_id,
            "checkin_location": r.checkin_location,
            "checkin_time": r.checkin_time.isoformat() if r.checkin_time else None,
            "checkout_location": r.checkout_location,
            "checkout_time": r.checkout_time.isoformat() if r.checkout_time else None,
            "content": r.content,
            "remark": r.remark,
            "images": r.images or [],
            "abnormal_count": r.abnormal_count,
            "status": r.status,
        }
        for r in recs
    ]
    return detail


@router.post("/work-orders/{work_order_id}/accept")
async def accept_work_order(
    work_order_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    if wo.status != "待接单":
        raise HTTPException(status_code=400, detail=f"当前状态为【{wo.status}】，仅待接单工单可接受")
    wo.status = "待完成"
    if not wo.inspector_id:
        wo.inspector_id = current_user.id
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"接受工单 {wo.order_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=wo.id,
    )
    await db.commit()
    return {"id": wo.id, "order_no": wo.order_no, "status": wo.status, "message": "接单成功，进入待完成状态"}


@router.post("/work-orders/{work_order_id}/reject")
async def reject_work_order(
    work_order_id: str,
    req: WorkOrderActionRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    if wo.status not in ("待接单", "待完成"):
        raise HTTPException(status_code=400, detail=f"当前状态【{wo.status}】不允许退回")
    wo.status = "已退回"
    wo.reject_reason = req.reason or "运维人员申请退回改派"
    target_notify = wo.created_by or current_user.id
    await push_work_order_message(
        db,
        wo=wo,
        recipient_id=target_notify,
        msg_type="工单退回提醒",
        title=f"【退回】{wo.order_name} ({wo.order_no})",
        content=f"{current_user.real_name} 退回了工单，原因：{wo.reject_reason}",
    )
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"退回工单 {wo.order_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=wo.id,
        detail={"reason": wo.reject_reason},
    )
    await db.commit()
    return {"id": wo.id, "order_no": wo.order_no, "status": wo.status, "reject_reason": wo.reject_reason}


@router.post("/work-orders/{work_order_id}/cancel")
async def cancel_work_order(
    work_order_id: str,
    req: WorkOrderActionRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    if wo.status == "已完成":
        raise HTTPException(status_code=400, detail="已完成工单不可取消")
    wo.status = "已取消"
    wo.cancel_reason = req.reason or "管理员取消工单"
    subs = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id == wo.id))).scalars().all()
    for s in subs:
        if s.status != "已完成":
            s.status = "已取消"
    if wo.inspector_id:
        await push_work_order_message(
            db,
            wo=wo,
            recipient_id=wo.inspector_id,
            msg_type="工单取消提醒",
            title=f"【取消】{wo.order_name} ({wo.order_no})",
            content=f"工单已被 {current_user.real_name} 取消，原因：{wo.cancel_reason}",
        )
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"取消工单 {wo.order_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=wo.id,
        detail={"reason": wo.cancel_reason},
    )
    await db.commit()
    return {"id": wo.id, "order_no": wo.order_no, "status": wo.status}


@router.post("/work-orders/{work_order_id}/redispatch")
async def redispatch_work_order(
    work_order_id: str,
    req: WorkOrderActionRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    if wo.status != "已退回":
        raise HTTPException(status_code=400, detail="仅已退回工单支持重新下发")
    wo.status = "待接单"
    if req.new_inspector_id:
        wo.inspector_id = req.new_inspector_id
        subs = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id == wo.id))).scalars().all()
        for s in subs:
            if not s.is_locked:
                s.assignee_id = req.new_inspector_id
    if wo.inspector_id:
        await push_work_order_message(
            db,
            wo=wo,
            recipient_id=wo.inspector_id,
            msg_type="紧急工单提醒",
            title=f"【重新下发】{wo.order_name} ({wo.order_no})",
            content=f"管理员 {current_user.real_name} 已将退回工单重新下发给您，请及时接单。",
        )
    await db.commit()
    return {"id": wo.id, "order_no": wo.order_no, "status": wo.status, "inspector_id": wo.inspector_id}


@router.get("/work-orders/{work_order_id}/subtasks")
async def get_work_order_subtasks(
    work_order_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    subs = (
        await db.execute(
            select(WorkOrderSubtask)
            .where(WorkOrderSubtask.work_order_id == work_order_id)
            .order_by(WorkOrderSubtask.sequence)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "work_order_id": s.work_order_id,
                "station_id": s.station_id,
                "station_name": st_map[s.station_id].station_name if s.station_id in st_map else "",
                "assignee_id": s.assignee_id,
                "sequence": s.sequence,
                "plan_date": str(s.plan_date),
                "status": s.status,
                "is_locked": s.is_locked,
                "completed_at": s.completed_at.isoformat() if s.completed_at else None,
            }
            for s in subs
        ]
    }


@router.get("/work-orders/{work_order_id}/export")
async def export_work_order_excel(
    work_order_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    detail = await get_work_order_detail(work_order_id, current_user, db)
    content = build_work_order_excel(detail, detail["subtasks"], detail["inspections"])
    filename = quote(f"{detail['order_no']}_工单明细.xlsx")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.get("/subtasks")
async def list_my_subtasks(
    keyword: Optional[str] = Query(default=None, description="模糊搜索工单编号/工单名称/站点名称"),
    status: Optional[str] = Query(default=None),
    order_type: Optional[str] = Query(default=None),
    mine_only: bool = Query(default=False),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """模块 5：作业管理 - 展示用户名下所有作业子任务及复杂模糊查询。"""
    wo_stmt = apply_work_order_scope(select(WorkOrder), current_user)
    orders = (await db.execute(wo_stmt)).scalars().all()
    wo_map = {o.id: o for o in orders}
    if not wo_map:
        return {"items": [], "total": 0}

    sub_stmt = select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id.in_(list(wo_map.keys())))
    if mine_only or current_user.data_scope == "personal":
        sub_stmt = sub_stmt.where(
            or_(WorkOrderSubtask.assignee_id == current_user.id, WorkOrderSubtask.assignee_id.is_(None))
        )
    if status:
        sub_stmt = sub_stmt.where(WorkOrderSubtask.status == status)

    subs = (await db.execute(sub_stmt.order_by(WorkOrderSubtask.plan_date, WorkOrderSubtask.sequence))).scalars().all()
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    user_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}

    items = []
    for s in subs:
        wo = wo_map.get(s.work_order_id)
        if not wo:
            continue
        if order_type and wo.order_type != order_type:
            continue
        st = st_map.get(s.station_id)
        assignee = user_map.get(s.assignee_id) if s.assignee_id else None
        row = {
            "id": s.id,
            "work_order_id": wo.id,
            "order_no": wo.order_no,
            "order_name": wo.order_name,
            "order_type": wo.order_type,
            "time_status": wo.time_status,
            "station_id": s.station_id,
            "station_name": st.station_name if st else "",
            "station_address": st.address if st else "",
            "station_lat": st.latitude if st else None,
            "station_lng": st.longitude if st else None,
            "assignee_id": s.assignee_id,
            "assignee_name": assignee.real_name if assignee else "",
            "sequence": s.sequence,
            "plan_date": str(s.plan_date),
            "status": s.status,
            "is_locked": s.is_locked,
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        if keyword:
            kw = keyword.strip().lower()
            if not (kw in row["order_no"].lower() or kw in row["order_name"].lower() or kw in row["station_name"].lower()):
                continue
        items.append(row)

    return {"items": items, "total": len(items)}


@router.post("/subtasks/{subtask_id}/start")
async def start_subtask_inspection(
    subtask_id: str,
    lat: Optional[float] = Query(default=None),
    lng: Optional[float] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sub = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.id == subtask_id))).scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="作业子任务不存在")
    st = (await db.execute(select(Station).where(Station.id == sub.station_id))).scalar_one_or_none()

    gps_distance_m = None
    gps_warning = None
    if lat is not None and lng is not None and st:
        gps_distance_m = haversine_meters(lat, lng, st.latitude, st.longitude)
        if gps_distance_m > 500:
            gps_warning = f"签到定位距离目标站点 {gps_distance_m:.0f}m，超过 500m 围栏阈值，已记录风控标记"

    sub.status = "巡检中"
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == sub.work_order_id))).scalar_one_or_none()
    if wo and wo.status == "待接单":
        wo.status = "待完成"
    await db.commit()
    return {
        "subtask_id": sub.id,
        "status": sub.status,
        "checkin_time": datetime.utcnow().isoformat(),
        "gps_distance_m": gps_distance_m,
        "gps_warning": gps_warning,
        "operator": current_user.real_name,
    }


@router.post("/inspections")
async def submit_inspection(
    req: InspectionCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.4 & 5.1: 巡检情况录入（支持5类工单、多图、分类显示、正常/异常勾选、200字备注）."""
    sub = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.id == req.subtask_id))).scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="子任务不存在")
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == sub.work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="关联工单不存在")

    abnormal_count = sum(1 for it in req.items if it.check_result == "异常")
    now = datetime.utcnow()
    rec = InspectionRecord(
        subtask_id=sub.id,
        work_order_id=wo.id,
        inspector_id=current_user.id,
        checkin_location=req.checkin_location,
        checkin_lat=req.checkin_lat,
        checkin_lng=req.checkin_lng,
        checkin_time=now,
        checkout_location=req.checkout_location,
        checkout_lat=req.checkout_lat,
        checkout_lng=req.checkout_lng,
        checkout_time=now,
        content={"categories": [it.model_dump() for it in req.items], "order_type": wo.order_type},
        remark=req.remark,
        images=req.images,
        abnormal_count=abnormal_count,
        status="已完成" if req.complete_subtask else "巡检中",
    )
    db.add(rec)
    await db.flush()

    for it in req.items:
        db.add(
            InspectionItem(
                record_id=rec.id,
                category=it.category,
                item_name=it.item_name,
                check_result=it.check_result,
                remark=it.remark,
                images=it.images,
            )
        )

    if req.complete_subtask:
        sub.status = "已完成"
        sub.is_locked = True
        sub.completed_at = now
    else:
        sub.status = "巡检中"

    # Check if all subtasks of this work order are now completed -> auto close main work order
    all_subs = (
        await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id == wo.id))
    ).scalars().all()
    if all_subs and all(s.status == "已完成" for s in all_subs):
        wo.status = "已完成"

    await record_operation_log(
        db,
        log_type="operation",
        module="inspection",
        action=f"录入巡检记录 ({wo.order_no} #{sub.sequence})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=rec.id,
        detail={"abnormal_count": abnormal_count, "image_count": len(req.images), "work_order_status": wo.status},
    )
    await db.commit()
    return {
        "record_id": rec.id,
        "subtask_id": sub.id,
        "subtask_status": sub.status,
        "work_order_status": wo.status,
        "abnormal_count": abnormal_count,
        "remark": rec.remark,
        "images": rec.images,
    }


@router.get("/inspections/checklist")
async def get_inspection_checklist(
    subtask_id: Optional[str] = Query(default=None),
    order_type: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """按工单类型（巡视/特巡/消缺/设备检查/其他）返回对应的热配置标准巡检检查项模板。"""
    from app.services.inspection_templates import get_template_for_order_type

    station_name = ""
    resolved_type = order_type or "巡视"
    if subtask_id:
        sub = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.id == subtask_id))).scalar_one_or_none()
        if sub:
            st = (await db.execute(select(Station).where(Station.id == sub.station_id))).scalar_one_or_none()
            wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == sub.work_order_id))).scalar_one_or_none()
            station_name = st.station_name if st else ""
            if wo and not order_type:
                resolved_type = wo.order_type

    tpl = await get_template_for_order_type(db, resolved_type)
    return {
        "template_name": tpl["template_name"],
        "description": tpl.get("description", ""),
        "station_name": station_name,
        "order_type": resolved_type,
        "rule_version": tpl.get("rule_version", "v1.0.0"),
        "items": tpl["items"],
    }


@router.get("/inspections/{subtask_id}")
async def get_inspection_detail(
    subtask_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    recs = (
        await db.execute(
            select(InspectionRecord)
            .where(InspectionRecord.subtask_id == subtask_id)
            .order_by(desc(InspectionRecord.created_at))
        )
    ).scalars().all()
    out = []
    for r in recs:
        items = (await db.execute(select(InspectionItem).where(InspectionItem.record_id == r.id))).scalars().all()
        out.append(
            {
                "id": r.id,
                "subtask_id": r.subtask_id,
                "work_order_id": r.work_order_id,
                "checkin_location": r.checkin_location,
                "checkin_time": r.checkin_time.isoformat() if r.checkin_time else None,
                "checkout_location": r.checkout_location,
                "checkout_time": r.checkout_time.isoformat() if r.checkout_time else None,
                "remark": r.remark,
                "images": r.images or [],
                "abnormal_count": r.abnormal_count,
                "status": r.status,
                "items": [
                    {
                        "id": it.id,
                        "category": it.category,
                        "item_name": it.item_name,
                        "check_result": it.check_result,
                        "remark": it.remark,
                        "images": it.images or [],
                    }
                    for it in items
                ],
            }
        )
    return {"subtask_id": subtask_id, "records": out}
