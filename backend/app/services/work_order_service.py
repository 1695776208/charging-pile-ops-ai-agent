from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import record_operation_log
from app.core.security import (
    CurrentUserContext,
    DATA_SCOPE_PERSONAL,
    DATA_SCOPE_PLATFORM,
    DATA_SCOPE_PROJECT,
    DATA_SCOPE_STATION,
)
from app.models.entities import (
    Message,
    Project,
    Station,
    SysParam,
    User,
    WorkOrder,
    WorkOrderSubtask,
)


def calculate_subtask_count(
    order_type: str,
    station_count: int,
    inspect_cycle_count: int,
    inspect_frequency: str,
    inspect_count: int,
) -> dict[str, Any]:
    """Deterministic hard-constraint formula strictly matching Specification Section 3.4:
    - 巡视 / 设备检查 / 其他工单: 子任务数量 = 站点数量 × 巡检周期 × 巡检频率(次/周期)
    - 特巡工单: 子任务数量 = 站点数量 × 巡检次数
    - 消缺工单: 生成 1 个子任务
    """
    s_cnt = max(1, int(station_count))
    cycle = max(1, int(inspect_cycle_count))
    freq_multiplier = {"日": 1, "周": 1, "半月": 1, "月": 1}.get(inspect_frequency, 1)
    per_cycle_freq = max(1, int(inspect_count))

    if order_type == "消缺":
        total = 1
        formula = "消缺工单固定生成 1 个子任务"
    elif order_type == "特巡":
        total = s_cnt * per_cycle_freq
        formula = f"特巡工单 = 站点数量({s_cnt}) × 巡检次数({per_cycle_freq}) = {total}"
    else:
        total = s_cnt * cycle * per_cycle_freq * freq_multiplier
        formula = f"{order_type}工单 = 站点数量({s_cnt}) × 巡检周期({cycle}) × 巡检频率({per_cycle_freq}次/{inspect_frequency}) = {total}"

    # Cap pathological input safely while preserving accuracy for normal schedules
    total = min(total, 365)
    return {"subtask_count": total, "formula": formula}


def apply_work_order_scope(stmt, user: CurrentUserContext):
    """Apply 4-tier data permission filtering strictly per Section 3.3 & 3.4."""
    if user.data_scope == DATA_SCOPE_PLATFORM:
        return stmt
    if user.data_scope == DATA_SCOPE_PROJECT and user.project_id:
        return stmt.where(WorkOrder.project_id == user.project_id)
    if user.data_scope == DATA_SCOPE_STATION and user.station_id:
        return stmt.where(WorkOrder.station_id == user.station_id)
    # personal
    return stmt.where(or_(WorkOrder.inspector_id == user.id, WorkOrder.created_by == user.id))


async def get_active_rule_version(db: AsyncSession, param_key: str = "work_order_rules") -> str:
    res = await db.execute(select(SysParam).where(SysParam.param_key == param_key))
    param = res.scalar_one_or_none()
    return param.rule_version if param else "v1.0.0"


async def create_work_order_with_subtasks(
    db: AsyncSession,
    *,
    order_name: str,
    order_type: str,
    project_id: str,
    station_id: str,
    station_ids: list[str],
    inspector_id: Optional[str],
    inspect_start_date: date,
    inspect_end_date: date,
    inspect_frequency: str,
    inspect_cycle_count: int,
    inspect_count: int,
    time_status: str = "正常",
    remark: Optional[str] = None,
    source_fault_id: Optional[str] = None,
    created_by: Optional[str] = None,
    operator_name: str = "system",
) -> tuple[WorkOrder, list[WorkOrderSubtask], str]:
    target_stations = station_ids if station_ids else [station_id]
    if station_id not in target_stations:
        target_stations = [station_id] + list(target_stations)

    calc = calculate_subtask_count(
        order_type=order_type,
        station_count=len(target_stations),
        inspect_cycle_count=inspect_cycle_count,
        inspect_frequency=inspect_frequency,
        inspect_count=inspect_count,
    )
    rule_ver = await get_active_rule_version(db)
    day_prefix = f"WO-{datetime.utcnow().strftime('%Y%m%d')}-"
    existing_nos = (
        await db.execute(select(WorkOrder.order_no).where(WorkOrder.order_no.like(f"{day_prefix}%")))
    ).scalars().all()
    max_seq = 0
    for eno in existing_nos:
        try:
            max_seq = max(max_seq, int(eno.rsplit("-", 1)[-1]))
        except ValueError:
            pass
    order_no = f"{day_prefix}{max_seq + 1:04d}"

    # Determine time_status dynamically if deadline is near/past
    today = date.today()
    computed_time_status = time_status
    if inspect_end_date < today:
        computed_time_status = "逾期"
    elif inspect_end_date <= today + timedelta(days=1) and time_status == "正常":
        computed_time_status = "紧急"

    initial_status = "待派单" if not inspector_id else "待接单"
    wo = WorkOrder(
        order_no=order_no,
        order_name=order_name,
        order_type=order_type,
        project_id=project_id,
        station_id=station_id,
        station_ids=target_stations,
        status=initial_status,
        time_status=computed_time_status,
        inspector_id=inspector_id,
        inspect_start_date=inspect_start_date,
        inspect_end_date=inspect_end_date,
        inspect_frequency=inspect_frequency,
        inspect_cycle_count=inspect_cycle_count,
        inspect_count=inspect_count,
        remark=remark,
        rule_version=rule_ver,
        source_fault_id=source_fault_id,
        created_by=created_by,
    )
    db.add(wo)
    await db.flush()

    total_days = max(1, (inspect_end_date - inspect_start_date).days + 1)
    subtasks: list[WorkOrderSubtask] = []
    for idx in range(calc["subtask_count"]):
        st_id = target_stations[idx % len(target_stations)]
        day_offset = int((idx * total_days) / max(1, calc["subtask_count"]))
        sub = WorkOrderSubtask(
            work_order_id=wo.id,
            station_id=st_id,
            assignee_id=inspector_id,
            sequence=idx + 1,
            plan_date=inspect_start_date + timedelta(days=day_offset),
            status="待完成",
            is_locked=False,
        )
        db.add(sub)
        subtasks.append(sub)

    await db.flush()

    # Push reminder message if urgent/overdue
    if inspector_id and computed_time_status in ("紧急", "逾期"):
        await push_work_order_message(
            db,
            wo=wo,
            recipient_id=inspector_id,
            msg_type="逾期工单提醒" if computed_time_status == "逾期" else "紧急工单提醒",
            title=f"【{computed_time_status}】{wo.order_name} ({wo.order_no})",
            content=f"您有新的{computed_time_status}{wo.order_type}工单待接单，共生成 {len(subtasks)} 个子任务，计划截止 {wo.inspect_end_date}。",
        )

    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"创建工单 {wo.order_no}",
        operator_id=created_by,
        operator_name=operator_name,
        target_id=wo.id,
        detail={"order_type": order_type, "subtask_count": len(subtasks), "formula": calc["formula"], "rule_version": rule_ver},
    )
    return wo, subtasks, calc["formula"]


async def push_work_order_message(
    db: AsyncSession,
    *,
    wo: WorkOrder,
    recipient_id: str,
    msg_type: str,
    title: str,
    content: str,
) -> Message:
    proj = (await db.execute(select(Project).where(Project.id == wo.project_id))).scalar_one_or_none()
    st = (await db.execute(select(Station).where(Station.id == wo.station_id))).scalar_one_or_none()
    insp = (
        (await db.execute(select(User).where(User.id == wo.inspector_id))).scalar_one_or_none()
        if wo.inspector_id
        else None
    )
    msg = Message(
        user_id=recipient_id,
        msg_type=msg_type,
        title=title,
        content=content,
        work_order_id=wo.id,
        detail_payload={
            "order_type": wo.order_type,
            "order_no": wo.order_no,
            "order_name": wo.order_name,
            "project_name": proj.project_name if proj else "",
            "station_name": st.station_name if st else "",
            "inspector_name": insp.real_name if insp else "未指派",
            "inspect_date": f"{wo.inspect_start_date} ~ {wo.inspect_end_date}",
            "inspect_frequency": wo.inspect_frequency,
            "inspect_count": wo.inspect_count,
            "remark": wo.remark or "",
        },
        is_read=False,
    )
    db.add(msg)
    await db.flush()
    return msg


async def scan_due_and_overdue_orders(db: AsyncSession) -> dict[str, Any]:
    """Scheduled task (Section 3.4): Detect near-due & overdue work orders and push messages."""
    today = date.today()
    soon_date = today + timedelta(days=1)

    res = await db.execute(
        select(WorkOrder).where(WorkOrder.status.in_(["待接单", "待完成"]))
    )
    orders = res.scalars().all()
    marked_overdue = 0
    marked_urgent = 0
    messages_sent = 0

    for wo in orders:
        new_ts = wo.time_status
        msg_type = None
        if wo.inspect_end_date < today:
            new_ts = "逾期"
            if wo.time_status != "逾期":
                marked_overdue += 1
            msg_type = "逾期工单提醒"
        elif wo.inspect_end_date <= soon_date:
            new_ts = "紧急"
            if wo.time_status != "紧急":
                marked_urgent += 1
            msg_type = "紧急工单提醒"

        wo.time_status = new_ts
        if msg_type and wo.inspector_id:
            # Avoid spamming duplicate unread reminders for the same order & type
            existing = await db.execute(
                select(func.count(Message.id)).where(
                    Message.work_order_id == wo.id,
                    Message.msg_type == msg_type,
                    Message.is_read == False,  # noqa: E712
                )
            )
            if (existing.scalar() or 0) == 0:
                await push_work_order_message(
                    db,
                    wo=wo,
                    recipient_id=wo.inspector_id,
                    msg_type=msg_type,
                    title=f"【定时检测-{new_ts}】{wo.order_name}",
                    content=f"工单 {wo.order_no} 截止日期 {wo.inspect_end_date}，当前状态【{wo.status}】，请尽快处理。",
                )
                messages_sent += 1

    await db.commit()
    return {
        "scanned": len(orders),
        "marked_overdue": marked_overdue,
        "marked_urgent": marked_urgent,
        "messages_sent": messages_sent,
    }
