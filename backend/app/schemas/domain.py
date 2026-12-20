from __future__ import annotations

from datetime import date, datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field, field_validator


# ---- Auth & User ----
class PasswordLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class WechatLoginRequest(BaseModel):
    code: str = Field(..., description="微信小程序 wx.login 临时凭证")
    phone: Optional[str] = Field(default=None, description="微信授权手机号")
    phone_code: Optional[str] = Field(default=None, description="微信手机号授权码")
    nickname: Optional[str] = Field(default=None, description="微信昵称")
    avatar_url: Optional[str] = None


class UserProfileUpdate(BaseModel):
    real_name: Optional[str] = Field(default=None, max_length=64)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=128)
    avatar_url: Optional[str] = None
    shift_status: Optional[str] = None
    skills: Optional[List[str]] = None


class RoleCreateRequest(BaseModel):
    role_code: str = Field(..., min_length=2, max_length=64)
    role_name: str = Field(..., min_length=2, max_length=128)
    data_scope: str = Field(default="personal", pattern="^(personal|station|project|platform)$")
    description: Optional[str] = None
    permission_codes: List[str] = Field(default_factory=list)


class RoleUpdateRequest(BaseModel):
    role_name: Optional[str] = Field(default=None, min_length=2, max_length=128)
    data_scope: Optional[str] = Field(default=None, pattern="^(personal|station|project|platform)$")
    description: Optional[str] = None
    permission_codes: Optional[List[str]] = None


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    real_name: str = Field(..., min_length=1, max_length=64)
    phone: str = Field(..., min_length=6, max_length=32)
    email: Optional[str] = None
    password: str = Field(default="Admin@123", min_length=6, max_length=64)
    project_id: Optional[str] = None
    station_id: Optional[str] = None
    role_id: Optional[str] = None
    is_active: bool = True
    skills: List[str] = Field(default_factory=list)


class UserUpdateRequest(BaseModel):
    real_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    project_id: Optional[str] = None
    station_id: Optional[str] = None
    role_id: Optional[str] = None
    is_active: Optional[bool] = None
    approval_status: Optional[str] = None
    shift_status: Optional[str] = None
    skills: Optional[List[str]] = None


# ---- Work Order & Inspection ----
class WorkOrderCreateRequest(BaseModel):
    order_name: str = Field(..., min_length=2, max_length=128)
    order_type: str = Field(..., pattern="^(巡视|特巡|消缺|设备检查|其他)$")
    project_id: str
    station_id: str
    station_ids: List[str] = Field(default_factory=list)
    inspector_id: Optional[str] = None
    inspect_start_date: date
    inspect_end_date: date
    inspect_frequency: str = Field(default="半月", pattern="^(日|周|半月|月)$")
    inspect_cycle_count: int = Field(default=1, ge=1, le=365)
    inspect_count: int = Field(default=1, ge=1, le=100)
    time_status: str = Field(default="正常", pattern="^(正常|紧急|逾期)$")
    remark: Optional[str] = None
    source_fault_id: Optional[str] = None
    save_as_unassigned: bool = False


class WorkOrderUpdateRequest(BaseModel):
    order_name: Optional[str] = None
    inspector_id: Optional[str] = None
    status: Optional[str] = None
    time_status: Optional[str] = None
    inspect_start_date: Optional[date] = None
    inspect_end_date: Optional[date] = None
    remark: Optional[str] = None


class WorkOrderActionRequest(BaseModel):
    reason: Optional[str] = Field(default="", max_length=255)
    new_inspector_id: Optional[str] = None


class InspectionItemInput(BaseModel):
    category: str = Field(default="常规巡检", max_length=64)
    item_name: str = Field(..., max_length=128)
    check_result: str = Field(default="正常", pattern="^(正常|异常)$")
    remark: Optional[str] = Field(default="", max_length=200)
    images: List[str] = Field(default_factory=list)


class InspectionCreateRequest(BaseModel):
    subtask_id: str
    checkin_location: Optional[str] = "现场GPS签到"
    checkin_lat: Optional[float] = None
    checkin_lng: Optional[float] = None
    checkout_location: Optional[str] = "现场GPS签退"
    checkout_lat: Optional[float] = None
    checkout_lng: Optional[float] = None
    items: List[InspectionItemInput] = Field(default_factory=list)
    remark: Optional[str] = Field(default="", max_length=200)
    images: List[str] = Field(default_factory=list)
    complete_subtask: bool = True

    @field_validator("remark")
    @classmethod
    def check_remark_len(cls, v: Optional[str]) -> Optional[str]:
        if v and len(v) > 200:
            raise ValueError("巡检备注不能超过200字")
        return v


# ---- Fault ----
class FaultReportCreateRequest(BaseModel):
    id: Optional[str] = None  # allow updating an existing draft
    project_id: Optional[str] = None
    station_id: str
    pile_id: Optional[str] = None
    pile_asset_code: Optional[str] = ""
    fault_level: str = Field(default="一般", pattern="^(一般|严重|危急)$")
    fault_category: str = Field(default="充电模块故障", max_length=64)
    description: str = Field(..., min_length=2)
    images: List[str] = Field(default_factory=list)
    save_as_draft: bool = False


class FaultVerifyRequest(BaseModel):
    fault_id: str
    verify_status: str = Field(..., pattern="^(核查通过|核查驳回)$")
    verify_level: str = Field(..., pattern="^(一般|严重|危急)$")
    verify_desc: str = Field(..., min_length=2)
    images: List[str] = Field(default_factory=list)
    auto_create_work_order: bool = False


# ---- Asset Ledger (Phase 2 fields) ----
class ExtinguisherItemSchema(BaseModel):
    code: Optional[str] = ""
    spec: str = Field(..., min_length=1, max_length=64)
    manufacture_date: str = Field(..., min_length=4, max_length=32)


class StationLedgerUpdateRequest(BaseModel):
    station_name: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    terrain_type: Optional[str] = None
    gun_count: Optional[int] = Field(default=None, ge=0)
    extinguisher_status: Optional[str] = Field(default=None, pattern="^(有|无)$")
    extinguisher_items: Optional[List[ExtinguisherItemSchema]] = None
    camera_dome_count: Optional[int] = Field(default=None, ge=0)
    camera_bullet_count: Optional[int] = Field(default=None, ge=0)
    camera_password: Optional[str] = None


# ---- System Param / Rule Hot-Reload ----
class SysParamUpdateRequest(BaseModel):
    param_value: dict[str, Any]
    description: Optional[str] = None
    bump_version: bool = True


# ---- AI Agent ----
class CreateAgentTaskRequest(BaseModel):
    task_type: str = Field(default="maintenance_workflow")
    tenant_id: str = Field(default="default-tenant")
    project_id: Optional[str] = None
    station_id: Optional[str] = None
    schedule_date: Optional[str] = None
    time_window: str = Field(default="08:00-18:00")
    order_type: str = Field(default="巡视")
    source_work_order_id: Optional[str] = None
    station_ids: List[str] = Field(default_factory=list)
    inspect_frequency: str = Field(default="半月")
    inspect_cycle_count: int = Field(default=1, ge=1)
    inspect_count: int = Field(default=1, ge=1)
    report_type: str = Field(default="instant")
    extra_context: dict[str, Any] = Field(default_factory=dict)


class ConfirmAgentTaskRequest(BaseModel):
    approved: bool = True
    plan_id: str = Field(default="A")
    adjustments: List[dict[str, Any]] = Field(default_factory=list)
    comment: Optional[str] = ""


class ReplanAgentTaskRequest(BaseModel):
    event_type: str = Field(default="人员缺勤")
    severity: str = Field(default="high")
    description: str = Field(default="现场突发异常触发局部重排")
    affected_station_ids: List[str] = Field(default_factory=list)
    unavailable_user_ids: List[str] = Field(default_factory=list)
    auto_triggered: bool = False


class AIWorkOrderGenerateRequest(BaseModel):
    project_id: Optional[str] = None
    station_ids: List[str] = Field(default_factory=list)
    order_type: str = Field(default="巡视", pattern="^(巡视|特巡|消缺|设备检查|其他)$")
    schedule_date: Optional[str] = None
    inspect_frequency: str = Field(default="日", pattern="^(日|周|月)$")
    inspect_cycle_count: int = Field(default=1, ge=1)
    inspect_count: int = Field(default=1, ge=1)
    priority: str = Field(default="正常")


class AIFaultDiagnoseRequest(BaseModel):
    fault_id: Optional[str] = None
    station_id: Optional[str] = None
    pile_asset_code: Optional[str] = None
    description: str = Field(..., min_length=2)
    fault_level: Optional[str] = "一般"


class AIInspectionReportRequest(BaseModel):
    record_id: Optional[str] = None
    subtask_id: Optional[str] = None
    work_order_id: Optional[str] = None
    images: List[str] = Field(default_factory=list)
    raw_notes: Optional[str] = ""


class AIMaintenanceSuggestRequest(BaseModel):
    station_id: Optional[str] = None
    fault_id: Optional[str] = None
    diagnosis_summary: Optional[str] = ""
    context: Optional[str] = ""


class AIReportGenerateRequest(BaseModel):
    report_type: str = Field(default="instant", pattern="^(daily|weekly|monthly|instant)$")
    project_id: Optional[str] = None
    station_id: Optional[str] = None
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    push_channels: List[str] = Field(default_factory=lambda: ["in_app"])
    title: Optional[str] = None


class AIAssistantAskRequest(BaseModel):
    question: str = Field(..., min_length=1)
    report_id: Optional[str] = None
    station_id: Optional[str] = None
    category: Optional[str] = None


class AIRiskCheckRequest(BaseModel):
    work_order_id: Optional[str] = None
    fault_id: Optional[str] = None
    record_id: Optional[str] = None
    scope: str = Field(default="all")  # all / work_order / fault / inspection / verify


class KnowledgeCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    category: str = Field(default="SOP知识库")
    content_text: str = Field(..., min_length=5)
    dept_scope: str = Field(default="all")
    project_id: Optional[str] = None
    allowed_roles: List[str] = Field(default_factory=list)


class AIFeedbackRequest(BaseModel):
    task_id: Optional[str] = None
    report_id: Optional[str] = None
    knowledge_id: Optional[str] = None
    rating: int = Field(default=5, ge=1, le=5)
    accuracy_score: float = Field(default=1.0, ge=0.0, le=1.0)
    comment: str = ""
    human_correction: dict[str, Any] = Field(default_factory=dict)
