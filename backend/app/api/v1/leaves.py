from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.observability import record_operation_log
from app.core.security import (
    CurrentUserContext,
    DATA_SCOPE_PERSONAL,
    DATA_SCOPE_PLATFORM,
    DATA_SCOPE_PROJECT,
    DATA_SCOPE_STATION,
    get_current_user,
    require_dispatcher,
)
from app.models.entities import (
    LeaveRequest,
    Message,
    Project,
    Role,
    Station,
    User,
    WorkOrder,
    WorkOrderSubtask,
)
from app.services.work_order_service import push_work_order_message

router = APIRouter(prefix="/leaves", tags=["请假管理与缺勤一键改派"])


class LeaveCreateRequest(BaseModel):
    leave_type: str = Field(default="事假", pattern="^(事假|病假|调休|年假)$")
    start_date: date
    end_date: date
    reason: str = Field(..., min_length=2, max_length=255)


class LeaveReviewRequest(BaseModel):
    status: str = Field(..., pattern="^(已批准|已驳回)$")
    approve_remark: Optional[str] = Field(default="", max_length=255)


class LeaveReassignRequest(BaseModel):
    replacement_user_id: Optional[str] = None


async def _find_field_replacement_candidates(db: AsyncSession, applicant: User) -> list[dict]:
    """仅返回同项目/全平台的在岗一线运维师傅（严禁将现场工单改派给平台调度管理员或片区主管）."""
    role_map = {r.id: r for r in (await db.execute(select(Role))).scalars().all()}
    st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
    active_orders = (
        await db.execute(select(WorkOrder).where(WorkOrder.status.in_(["待接单", "待完成"])))
    ).scalars().all()
    load_map: dict[str, int] = {}
    for o in active_orders:
        if o.inspector_id:
            load_map[o.inspector_id] = load_map.get(o.inspector_id, 0) + 1

    stmt = select(User).where(User.is_active == True, User.id != applicant.id, User.shift_status == "on_duty")  # noqa: E712
    if applicant.project_id:
        stmt = stmt.where(User.project_id == applicant.project_id)
    rows = (await db.execute(stmt)).scalars().all()

    def _is_field_staff(u: User) -> bool:
        r = role_map.get(u.role_id) if u.role_id else None
        return bool(r and r.data_scope == DATA_SCOPE_PERSONAL)

    field_rows = [u for u in rows if _is_field_staff(u)]
    if not field_rows:
        # 兜底：若同项目无在岗一线师傅，查找全平台在岗一线师傅（仍严禁给平台/项目管理员）
        all_active = (
            await db.execute(select(User).where(User.is_active == True, User.id != applicant.id, User.shift_status == "on_duty"))  # noqa: E712
        ).scalars().all()
        field_rows = [u for u in all_active if _is_field_staff(u)]

    field_rows.sort(
        key=lambda u: (
            0 if (applicant.station_id and u.station_id == applicant.station_id) else 1,
            load_map.get(u.id, 0),
            u.username,
        )
    )
    return [
        {
            "id": u.id,
            "real_name": u.real_name,
            "station_name": st_map.get(u.station_id, ""),
            "skills": u.skills or [],
            "active_order_count": load_map.get(u.id, 0),
        }
        for u in field_rows
    ]


@router.get("")
async def list_leaves(
    status: Optional[str] = None,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(LeaveRequest).order_by(desc(LeaveRequest.created_at))
    if current_user.data_scope == DATA_SCOPE_PERSONAL:
        stmt = stmt.where(LeaveRequest.user_id == current_user.id)
    elif current_user.data_scope == DATA_SCOPE_STATION and current_user.station_id:
        stmt = stmt.where(LeaveRequest.station_id == current_user.station_id)
    elif current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        stmt = stmt.where(LeaveRequest.project_id == current_user.project_id)
    if status:
        stmt = stmt.where(LeaveRequest.status == status)

    leaves = (await db.execute(stmt)).scalars().all()
    user_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    proj_map = {p.id: p for p in (await db.execute(select(Project))).scalars().all()}
    active_orders = (
        await db.execute(select(WorkOrder).where(WorkOrder.status.in_(["待接单", "待完成"])))
    ).scalars().all()

    orders_by_user: dict[str, list[dict]] = {}
    for wo in active_orders:
        if wo.inspector_id:
            orders_by_user.setdefault(wo.inspector_id, []).append(
                {
                    "id": wo.id,
                    "order_no": wo.order_no,
                    "order_name": wo.order_name,
                    "order_type": wo.order_type,
                    "status": wo.status,
                    "station_name": st_map[wo.station_id].station_name if wo.station_id in st_map else "",
                }
            )

    items = []
    for lv in leaves:
        u = user_map.get(lv.user_id)
        approver = user_map.get(lv.approver_id) if lv.approver_id else None
        st = st_map.get(lv.station_id) if lv.station_id else None
        pj = proj_map.get(lv.project_id) if lv.project_id else None
        unfinished = orders_by_user.get(lv.user_id, [])
        items.append(
            {
                "id": lv.id,
                "user_id": lv.user_id,
                "user_name": u.real_name if u else "",
                "phone": u.phone if u else "",
                "project_id": lv.project_id,
                "project_name": pj.project_name if pj else "",
                "station_id": lv.station_id,
                "station_name": st.station_name if st else "",
                "leave_type": lv.leave_type,
                "start_date": str(lv.start_date),
                "end_date": str(lv.end_date),
                "reason": lv.reason,
                "status": lv.status,
                "approver_name": approver.real_name if approver else "",
                "approve_remark": lv.approve_remark or "",
                "reassigned": lv.reassigned,
                "unfinished_orders": unfinished,
                "unfinished_count": len(unfinished),
                "created_at": lv.created_at.strftime("%Y-%m-%d %H:%M") if lv.created_at else "",
            }
        )
    return {"items": items, "total": len(items)}


@router.post("")
async def create_leave(
    req: LeaveCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if req.end_date < req.start_date:
        raise HTTPException(status_code=400, detail="请假结束日期不能早于开始日期")
    lv = LeaveRequest(
        user_id=current_user.id,
        project_id=current_user.project_id,
        station_id=current_user.station_id,
        leave_type=req.leave_type,
        start_date=req.start_date,
        end_date=req.end_date,
        reason=req.reason,
        status="待审批",
    )
    db.add(lv)
    await record_operation_log(
        db,
        log_type="operation",
        module="leave",
        action=f"提交{req.leave_type}申请 ({req.start_date}~{req.end_date})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
    )
    await db.commit()
    return {"id": lv.id, "status": lv.status}


@router.post("/{leave_id}/review")
async def review_leave(
    leave_id: str,
    req: LeaveReviewRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    lv = (await db.execute(select(LeaveRequest).where(LeaveRequest.id == leave_id))).scalar_one_or_none()
    if not lv:
        raise HTTPException(status_code=404, detail="请假记录不存在")

    lv.status = req.status
    lv.approver_id = current_user.id
    lv.approve_remark = req.approve_remark or ("同意请假" if req.status == "已批准" else "暂不批准")

    applicant = (await db.execute(select(User).where(User.id == lv.user_id))).scalar_one_or_none()
    affected_orders = []
    candidates = []

    if req.status == "已批准" and applicant:
        applicant.shift_status = "leave"
        orders = (
            await db.execute(
                select(WorkOrder).where(
                    WorkOrder.inspector_id == applicant.id,
                    WorkOrder.status.in_(["待接单", "待完成"]),
                )
            )
        ).scalars().all()
        st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
        affected_orders = [
            {
                "id": o.id,
                "order_no": o.order_no,
                "order_name": o.order_name,
                "order_type": o.order_type,
                "status": o.status,
                "station_name": st_map.get(o.station_id, ""),
            }
            for o in orders
        ]
        # Candidate replacements: strictly on-duty field engineers (never platform/project admins!)
        candidates = await _find_field_replacement_candidates(db, applicant)

    await record_operation_log(
        db,
        log_type="operation",
        module="leave",
        action=f"审批请假申请：{req.status}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=lv.id,
        detail={"affected_order_count": len(affected_orders)},
    )
    await db.commit()
    return {
        "id": lv.id,
        "status": lv.status,
        "affected_orders": affected_orders,
        "candidate_replacements": candidates,
    }


@router.post("/{leave_id}/reassign")
async def reassign_leave_orders(
    leave_id: str,
    req: LeaveReassignRequest,
    current_user: CurrentUserContext = Depends(require_dispatcher),
    db: AsyncSession = Depends(get_db),
):
    """审批请假后一键改派未完成工单（严格锁定已完成子任务，仅改派未完成部分）."""
    lv = (await db.execute(select(LeaveRequest).where(LeaveRequest.id == leave_id))).scalar_one_or_none()
    if not lv:
        raise HTTPException(status_code=404, detail="请假记录不存在")

    applicant = (await db.execute(select(User).where(User.id == lv.user_id))).scalar_one_or_none()
    if not applicant:
        raise HTTPException(status_code=404, detail="请假员工不存在")

    replacement = None
    if req.replacement_user_id:
        cand_user = (await db.execute(select(User).where(User.id == req.replacement_user_id))).scalar_one_or_none()
        if cand_user:
            cand_role = (await db.execute(select(Role).where(Role.id == cand_user.role_id))).scalar_one_or_none() if cand_user.role_id else None
            if cand_role and cand_role.data_scope in (DATA_SCOPE_PLATFORM, DATA_SCOPE_PROJECT):
                raise HTTPException(status_code=400, detail="不能将一线运维工单改派给平台或项目管理员，请选择在岗运维师傅")
            replacement = cand_user
    if not replacement:
        cand_list = await _find_field_replacement_candidates(db, applicant)
        if not cand_list:
            raise HTTPException(status_code=400, detail="当前无可用的在岗一线运维师傅可替班")
        replacement = (await db.execute(select(User).where(User.id == cand_list[0]["id"]))).scalar_one_or_none()
        if not replacement:
            raise HTTPException(status_code=400, detail="替班运维师傅不存在")

    orders = (
        await db.execute(
            select(WorkOrder).where(
                WorkOrder.inspector_id == applicant.id,
                WorkOrder.status.in_(["待接单", "待完成"]),
            )
        )
    ).scalars().all()

    reassigned_nos = []
    locked_skipped = 0
    for wo in orders:
        wo.inspector_id = replacement.id
        wo.status = "待接单"
        subs = (await db.execute(select(WorkOrderSubtask).where(WorkOrderSubtask.work_order_id == wo.id))).scalars().all()
        for s in subs:
            if s.is_locked or s.status == "已完成":
                locked_skipped += 1
            else:
                s.assignee_id = replacement.id
        await push_work_order_message(
            db,
            wo=wo,
            recipient_id=replacement.id,
            msg_type="紧急工单提醒",
            title=f"【请假代班改派】{wo.order_name}",
            content=f"因 {applicant.real_name} 请假，管理员已将该工单改派给您，请及时接单处理。",
        )
        reassigned_nos.append(wo.order_no)

    lv.reassigned = True
    await record_operation_log(
        db,
        log_type="dispatch_audit",
        module="leave_reassign",
        action=f"请假一键改派 {len(reassigned_nos)} 条工单给 {replacement.real_name}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=lv.id,
        detail={"from_user": applicant.real_name, "to_user": replacement.real_name, "orders": reassigned_nos, "locked_skipped": locked_skipped},
    )
    await db.commit()
    return {
        "reassigned_count": len(reassigned_nos),
        "reassigned_orders": reassigned_nos,
        "locked_subtasks_preserved": locked_skipped,
        "replacement_name": replacement.real_name,
    }
