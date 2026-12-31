from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, GUID, JSONType


def new_uuid() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.utcnow()


# ============================================================
# 1-3. 角色、权限与用户 (user / role / role_permission)
# ============================================================
class Role(Base):
    __tablename__ = "role"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    role_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role_name: Mapped[str] = mapped_column(String(128), index=True)
    # personal / station / project / platform
    data_scope: Mapped[str] = mapped_column(String(32), default="personal")
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class RolePermission(Base):
    __tablename__ = "role_permission"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    role_id: Mapped[str] = mapped_column(GUID(), ForeignKey("role.id", ondelete="CASCADE"), index=True)
    menu_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    permission_code: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class User(Base):
    __tablename__ = "user"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    real_name: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    wechat_openid: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True, index=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("project.id"), nullable=True, index=True)
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("station.id"), nullable=True, index=True)
    role_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("role.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    approval_status: Mapped[str] = mapped_column(String(32), default="approved")  # pending / approved / rejected
    skills: Mapped[list] = mapped_column(JSONType, default=list)
    shift_status: Mapped[str] = mapped_column(String(32), default="on_duty")  # on_duty / off_duty / leave
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ============================================================
# 4-6. 项目、站点与充电桩 (project / station / charging_pile)
# ============================================================
class Project(Base):
    __tablename__ = "project"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    project_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    project_name: Mapped[str] = mapped_column(String(128), index=True)
    region: Mapped[str] = mapped_column(String(64), default="华东区")
    manager_name: Mapped[str] = mapped_column(String(64), default="")
    manager_phone: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Station(Base):
    __tablename__ = "station"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(GUID(), ForeignKey("project.id"), index=True)
    station_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    station_name: Mapped[str] = mapped_column(String(128), index=True)
    address: Mapped[str] = mapped_column(String(255), default="")
    latitude: Mapped[float] = mapped_column(Float, default=31.2304)
    longitude: Mapped[float] = mapped_column(Float, default=121.4737)
    terrain_type: Mapped[str] = mapped_column(String(32), default="城区平地")  # 城区平地/高速服务区/山区/园区地下
    pile_count: Mapped[int] = mapped_column(Integer, default=0)
    gun_count: Mapped[int] = mapped_column(Integer, default=0)  # 二期：追加充电枪数量显示
    # 二期：灭火器字段修改（增加“无”选项，单瓶录入规格、生产日期，动态表单）
    extinguisher_status: Mapped[str] = mapped_column(String(16), default="有")  # 有 / 无
    extinguisher_items: Mapped[list] = mapped_column(JSONType, default=list)
    # 二期：摄像头字段修改（球机数量、枪机数量、监控密码）
    camera_dome_count: Mapped[int] = mapped_column(Integer, default=0)
    camera_bullet_count: Mapped[int] = mapped_column(Integer, default=0)
    camera_password: Mapped[str] = mapped_column(String(128), default="")
    storage_capacity_kwh: Mapped[float] = mapped_column(Float, default=500.0)
    status: Mapped[str] = mapped_column(String(32), default="online")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class ChargingPile(Base):
    __tablename__ = "charging_pile"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(GUID(), ForeignKey("project.id"), index=True)
    station_id: Mapped[str] = mapped_column(GUID(), ForeignKey("station.id"), index=True)
    asset_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    pile_name: Mapped[str] = mapped_column(String(128))
    pile_type: Mapped[str] = mapped_column(String(32), default="直流快充桩")
    rated_power_kw: Mapped[float] = mapped_column(Float, default=120.0)
    gun_count: Mapped[int] = mapped_column(Integer, default=2)
    manufacturer: Mapped[str] = mapped_column(String(64), default="特来电/华为数字能源")
    model_no: Mapped[str] = mapped_column(String(64), default="DC-120K-Dual")
    status: Mapped[str] = mapped_column(String(32), default="online")  # online / fault / maintenance / offline
    last_maintain_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ============================================================
# 7-10. 工单、子任务、巡检记录与巡检项
# ============================================================
class WorkOrder(Base):
    __tablename__ = "work_order"
    __table_args__ = (
        Index("ix_work_order_status_time", "status", "time_status"),
        Index("ix_work_order_created_at", "created_at"),
        Index("ix_wo_created_id", "created_at", "id"),
        Index("ix_wo_proj_status_created_id", "project_id", "status", "created_at", "id"),
        Index("ix_wo_inspector_status_created", "inspector_id", "status", "created_at"),
        Index("ix_wo_station_created", "station_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    order_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    order_name: Mapped[str] = mapped_column(String(128), index=True)
    # 巡视 / 特巡 / 消缺 / 设备检查 / 其他
    order_type: Mapped[str] = mapped_column(String(32), index=True)
    project_id: Mapped[str] = mapped_column(GUID(), ForeignKey("project.id"), index=True)
    station_id: Mapped[str] = mapped_column(GUID(), ForeignKey("station.id"), index=True)
    station_ids: Mapped[list] = mapped_column(JSONType, default=list)
    # 待接单 / 待完成 / 已完成 / 已取消 / 已退回
    status: Mapped[str] = mapped_column(String(32), default="待接单", index=True)
    # 正常 / 紧急 / 逾期
    time_status: Mapped[str] = mapped_column(String(32), default="正常", index=True)
    inspector_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True, index=True)
    inspect_start_date: Mapped[date] = mapped_column(Date)
    inspect_end_date: Mapped[date] = mapped_column(Date)
    # 月 / 周 / 日
    inspect_frequency: Mapped[str] = mapped_column(String(16), default="日")
    inspect_cycle_count: Mapped[int] = mapped_column(Integer, default=1)
    inspect_count: Mapped[int] = mapped_column(Integer, default=1)
    remark: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reject_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    rule_version: Mapped[str] = mapped_column(String(32), default="v1.0.0")
    source_fault_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class WorkOrderSubtask(Base):
    __tablename__ = "work_order_subtask"
    __table_args__ = (
        Index("ix_subtask_assignee_plan_status", "assignee_id", "plan_date", "status"),
        Index("ix_subtask_wo_status", "work_order_id", "status"),
    )

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    work_order_id: Mapped[str] = mapped_column(GUID(), ForeignKey("work_order.id", ondelete="CASCADE"), index=True)
    station_id: Mapped[str] = mapped_column(GUID(), ForeignKey("station.id"), index=True)
    assignee_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True, index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=1)
    plan_date: Mapped[date] = mapped_column(Date, index=True)
    # 待完成 / 巡检中 / 已完成 / 已取消
    status: Mapped[str] = mapped_column(String(32), default="待完成", index=True)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class InspectionRecord(Base):
    __tablename__ = "inspection_record"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    subtask_id: Mapped[str] = mapped_column(GUID(), ForeignKey("work_order_subtask.id", ondelete="CASCADE"), index=True)
    work_order_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("work_order.id"), nullable=True, index=True)
    inspector_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True, index=True)
    checkin_location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    checkin_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    checkin_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    checkin_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    checkout_location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    checkout_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    checkout_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    checkout_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    content: Mapped[dict] = mapped_column(JSONType, default=dict)
    remark: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # 方案 3.4：200字备注
    images: Mapped[list] = mapped_column(JSONType, default=list)
    abnormal_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="已完成")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class InspectionItem(Base):
    __tablename__ = "inspection_item"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    record_id: Mapped[str] = mapped_column(GUID(), ForeignKey("inspection_record.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(64), default="常规巡检")
    item_name: Mapped[str] = mapped_column(String(128))
    check_result: Mapped[str] = mapped_column(String(16), default="正常")  # 正常 / 异常
    remark: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    images: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ============================================================
# 11-12. 故障上报与核查 (fault_report / fault_verification)
# ============================================================
class FaultReport(Base):
    __tablename__ = "fault_report"
    __table_args__ = (
        Index("ix_fault_proj_status_created", "project_id", "status", "created_at"),
        Index("ix_fault_station_level_created", "station_id", "fault_level", "created_at"),
    )

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    fault_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("project.id"), nullable=True, index=True)
    station_id: Mapped[str] = mapped_column(GUID(), ForeignKey("station.id"), index=True)
    pile_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("charging_pile.id"), nullable=True, index=True)
    pile_asset_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    reporter_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True, index=True)
    # 一般 / 严重 / 危急
    fault_level: Mapped[str] = mapped_column(String(16), default="一般", index=True)
    fault_category: Mapped[str] = mapped_column(String(64), default="充电模块故障")
    description: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[list] = mapped_column(JSONType, default=list)
    # 待上报 / 待核查 / 核查通过 / 核查驳回
    status: Mapped[str] = mapped_column(String(32), default="待核查", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class FaultVerification(Base):
    __tablename__ = "fault_verification"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    fault_id: Mapped[str] = mapped_column(GUID(), ForeignKey("fault_report.id", ondelete="CASCADE"), index=True)
    verifier_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True)
    verify_status: Mapped[str] = mapped_column(String(32))  # 核查通过 / 核查驳回
    verify_level: Mapped[str] = mapped_column(String(16))   # 一般 / 严重 / 危急
    verify_desc: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ============================================================
# 13-16. 台账、消息、通知与日报统计
# ============================================================
class AssetLedger(Base):
    __tablename__ = "asset_ledger"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    ledger_type: Mapped[str] = mapped_column(String(32), default="station", index=True)  # station / pile
    project_id: Mapped[str] = mapped_column(GUID(), ForeignKey("project.id"), index=True)
    station_id: Mapped[str] = mapped_column(GUID(), ForeignKey("station.id"), index=True)
    pile_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("charging_pile.id"), nullable=True)
    asset_code: Mapped[str] = mapped_column(String(64), index=True)
    asset_name: Mapped[str] = mapped_column(String(128), index=True)
    gun_count: Mapped[int] = mapped_column(Integer, default=0)
    extinguisher_status: Mapped[str] = mapped_column(String(16), default="有")
    extinguisher_details: Mapped[list] = mapped_column(JSONType, default=list)
    camera_dome_count: Mapped[int] = mapped_column(Integer, default=0)
    camera_bullet_count: Mapped[int] = mapped_column(Integer, default=0)
    camera_password: Mapped[str] = mapped_column(String(128), default="")
    extra_attrs: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        Index("ix_msg_user_read_created", "user_id", "is_read", "created_at"),
    )

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(GUID(), ForeignKey("user.id"), index=True)
    # 工单退回提醒 / 紧急工单提醒 / 逾期工单提醒 / 工单取消提醒 / 系统通知
    msg_type: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    work_order_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("work_order.id"), nullable=True)
    detail_payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class Notification(Base):
    __tablename__ = "notification"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    channel: Mapped[str] = mapped_column(String(32), index=True)  # feishu/email/in_app/wechat/wecom/dingtalk/sms
    recipient: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="sent")
    error_msg: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class StatisticsDaily(Base):
    __tablename__ = "statistics_daily"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("project.id"), nullable=True, index=True)
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("station.id"), nullable=True, index=True)
    total_orders: Mapped[int] = mapped_column(Integer, default=0)
    pending_orders: Mapped[int] = mapped_column(Integer, default=0)
    completed_orders: Mapped[int] = mapped_column(Integer, default=0)
    overdue_orders: Mapped[int] = mapped_column(Integer, default=0)
    completion_rate: Mapped[float] = mapped_column(Float, default=0.0)
    overdue_rate: Mapped[float] = mapped_column(Float, default=0.0)
    fault_total: Mapped[int] = mapped_column(Integer, default=0)
    fault_verified: Mapped[int] = mapped_column(Integer, default=0)
    energy_charge_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    energy_discharge_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    order_type_breakdown: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ============================================================
# 17-24. AI Agent 任务、追踪、Prompt、知识库、报告、异常、反馈、日志
# ============================================================
class AIAgentTask(Base):
    __tablename__ = "ai_agent_task"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    task_type: Mapped[str] = mapped_column(String(64), default="maintenance_workflow")
    tenant_id: Mapped[str] = mapped_column(String(64), default="default-tenant")
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    schedule_date: Mapped[str] = mapped_column(String(32), default="")
    time_window: Mapped[str] = mapped_column(String(64), default="08:00-18:00")
    # created / running / waiting_confirmation / completed / failed / replanning
    status: Mapped[str] = mapped_column(String(32), default="created", index=True)
    current_node: Mapped[str] = mapped_column(String(64), default="created")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    rule_version: Mapped[str] = mapped_column(String(32), default="v1.0.0")
    replan_count: Mapped[int] = mapped_column(Integer, default=0)
    input_payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    state_snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)
    candidate_plans: Mapped[list] = mapped_column(JSONType, default=list)
    scored_plans: Mapped[list] = mapped_column(JSONType, default=list)
    selected_plan: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    plan_explanation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confirmation: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    dispatch_result: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    report_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AIAgentTrace(Base):
    __tablename__ = "ai_agent_trace"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    task_id: Mapped[str] = mapped_column(GUID(), ForeignKey("ai_agent_task.id", ondelete="CASCADE"), index=True)
    node_name: Mapped[str] = mapped_column(String(64), index=True)
    agent_name: Mapped[str] = mapped_column(String(64), default="orchestrator")
    status: Mapped[str] = mapped_column(String(32), default="completed")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    model_name: Mapped[str] = mapped_column(String(64), default="deterministic-solver")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    input_summary: Mapped[dict] = mapped_column(JSONType, default=dict)
    output_summary: Mapped[dict] = mapped_column(JSONType, default=dict)
    error_msg: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class AIPromptTemplate(Base):
    __tablename__ = "ai_prompt_template"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    template_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    template_name: Mapped[str] = mapped_column(String(128))
    agent_name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32), default="v1.0")
    system_prompt: Mapped[str] = mapped_column(Text)
    user_prompt_template: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AIKnowledgeBase(Base):
    __tablename__ = "ai_knowledge_base"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    doc_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255), index=True)
    # 故障案例库 / 设备手册 / SOP知识库 / 运维制度
    category: Mapped[str] = mapped_column(String(64), default="SOP知识库", index=True)
    file_type: Mapped[str] = mapped_column(String(32), default="md")
    file_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    content_text: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    chunks_json: Mapped[list] = mapped_column(JSONType, default=list)
    parent_chunks_json: Mapped[list] = mapped_column(JSONType, default=list)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    parser_engine: Mapped[str] = mapped_column(String(64), default="native_markdown")
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    dept_scope: Mapped[str] = mapped_column(String(64), default="all")
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    allowed_roles: Mapped[list] = mapped_column(JSONType, default=list)
    version: Mapped[str] = mapped_column(String(32), default="v1.0")
    uploaded_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AIKnowledgeIngestTask(Base):
    """异步文档解析与向量化入库任务状态机 (queued -> parsing -> chunking -> indexing -> active/failed)."""

    __tablename__ = "ai_knowledge_ingest_task"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    filename: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(64), default="设备手册")
    dept_scope: Mapped[str] = mapped_column(String(64), default="all")
    file_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    # queued | parsing | chunking | indexing | active | deduplicated | failed
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    stage_message: Mapped[str] = mapped_column(String(255), default="已入队，等待后台解析")
    doc_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    doc_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    parser_engine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    parent_chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    table_count: Mapped[int] = mapped_column(Integer, default=0)
    vector_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AIReport(Base):
    __tablename__ = "ai_report"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    report_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    # daily / weekly / monthly / instant
    report_type: Mapped[str] = mapped_column(String(32), index=True)
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    content: Mapped[dict] = mapped_column(JSONType, default=dict)
    markdown_text: Mapped[str] = mapped_column(Text, default="")
    file_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    push_channels: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(32), default="completed")
    created_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class AIExceptionEvent(Base):
    __tablename__ = "ai_exception_event"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    task_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    # 工单逾期/人员缺勤/车辆故障/故障误报/故障等级变更/巡检未完成/图片缺失/定位异常/报告生成失败/LLM调用异常/天气交通电价变化
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="high")
    source: Mapped[str] = mapped_column(String(64), default="monitor")
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    work_order_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    impact_analysis: Mapped[dict] = mapped_column(JSONType, default=dict)
    replan_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AIFeedback(Base):
    __tablename__ = "ai_feedback"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    task_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    report_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    knowledge_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    rating: Mapped[int] = mapped_column(Integer, default=5)
    accuracy_score: Mapped[float] = mapped_column(Float, default=1.0)
    comment: Mapped[str] = mapped_column(Text, default="")
    human_correction: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class OperationLog(Base):
    __tablename__ = "operation_log"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    # operation / login / rule_change / plan_audit / dispatch_audit / ai_audit
    log_type: Mapped[str] = mapped_column(String(32), default="operation", index=True)
    module: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(128))
    operator_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="system")
    target_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSONType, default=dict)
    ip_address: Mapped[str] = mapped_column(String(64), default="127.0.0.1")
    status: Mapped[str] = mapped_column(String(32), default="success")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


# ============================================================
# 25-29. 系统管理扩展表 (模块 1: 菜单/字典/参数与规则版本/附件/定时任务)
# ============================================================
class SysMenu(Base):
    __tablename__ = "sys_menu"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    parent_id: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True, index=True)
    menu_name: Mapped[str] = mapped_column(String(64))
    permission_code: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    route_path: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    menu_type: Mapped[str] = mapped_column(String(16), default="menu")  # dir / menu / button
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class SysDict(Base):
    __tablename__ = "sys_dict"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    dict_type: Mapped[str] = mapped_column(String(64), index=True)
    dict_label: Mapped[str] = mapped_column(String(64))
    dict_value: Mapped[str] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    remark: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class SysParam(Base):
    __tablename__ = "sys_param"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    param_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    param_name: Mapped[str] = mapped_column(String(128))
    param_value: Mapped[dict] = mapped_column(JSONType, default=dict)
    rule_version: Mapped[str] = mapped_column(String(32), default="v1.0.0")
    category: Mapped[str] = mapped_column(String(32), default="system")  # system / rule / ai / report
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class SysAttachment(Base):
    __tablename__ = "sys_attachment"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    file_name: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str] = mapped_column(String(255))
    file_url: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    biz_type: Mapped[str] = mapped_column(String(64), default="general")
    biz_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class ScheduledJob(Base):
    __tablename__ = "scheduled_job"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    job_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    job_name: Mapped[str] = mapped_column(String(128))
    cron_expr: Mapped[str] = mapped_column(String(64))
    handler_name: Mapped[str] = mapped_column(String(128))
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(32), default="idle")
    last_result: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class LeaveRequest(Base):
    __tablename__ = "leave_request"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(GUID(), ForeignKey("user.id"), index=True)
    project_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("project.id"), nullable=True, index=True)
    station_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("station.id"), nullable=True, index=True)
    leave_type: Mapped[str] = mapped_column(String(32), default="事假")  # 事假 / 病假 / 调休 / 年假
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(32), default="待审批", index=True)  # 待审批 / 已批准 / 已驳回
    approver_id: Mapped[Optional[str]] = mapped_column(GUID(), ForeignKey("user.id"), nullable=True)
    approve_remark: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    reassigned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AIChatSession(Base):
    """AI Copilot 多轮对话会话表（按用户隔离持久化，支持滑动窗口 + 滚动摘要上下文压缩）。"""

    __tablename__ = "ai_chat_session"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(GUID(), ForeignKey("user.id"), index=True)
    title: Mapped[str] = mapped_column(String(128), default="新对话")
    channel: Mapped[str] = mapped_column(String(32), default="h5")  # h5 / admin
    memory_summary: Mapped[str] = mapped_column(Text, default="")
    compressed_msg_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, index=True)


class AIChatMessage(Base):
    """AI Copilot 多轮消息明细表（含工具调用轨迹、行动卡片与追问建议）。"""

    __tablename__ = "ai_chat_message"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(GUID(), ForeignKey("ai_chat_session.id"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user / assistant
    content: Mapped[str] = mapped_column(Text, default="")
    tool_traces: Mapped[list] = mapped_column(JSONType, default=list)
    action_cards: Mapped[list] = mapped_column(JSONType, default=list)
    follow_ups: Mapped[list] = mapped_column(JSONType, default=list)
    model_used: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class AIExamPaper(Base):
    """基于 RAG 知识库生成的员工运维技能考核试卷表。"""

    __tablename__ = "ai_exam_paper"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    title: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(64), default="全部知识库")
    source_doc_titles: Mapped[list] = mapped_column(JSONType, default=list)
    questions: Mapped[list] = mapped_column(JSONType, default=list)
    pass_score: Mapped[int] = mapped_column(Integer, default=80)
    total_score: Mapped[int] = mapped_column(Integer, default=100)
    created_by: Mapped[Optional[str]] = mapped_column(GUID(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class AIExamAssignment(Base):
    """员工考核下发与作答阅卷记录表。"""

    __tablename__ = "ai_exam_assignment"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    paper_id: Mapped[str] = mapped_column(GUID(), ForeignKey("ai_exam_paper.id"), index=True)
    user_id: Mapped[str] = mapped_column(GUID(), ForeignKey("user.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="待作答", index=True)  # 待作答 / 已完成
    answers: Mapped[dict] = mapped_column(JSONType, default=dict)
    grading_detail: Mapped[list] = mapped_column(JSONType, default=list)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    ai_feedback: Mapped[str] = mapped_column(Text, default="")
    weak_topics: Mapped[list] = mapped_column(JSONType, default=list)
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
