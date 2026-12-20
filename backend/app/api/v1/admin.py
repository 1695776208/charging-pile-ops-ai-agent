from __future__ import annotations

from datetime import datetime
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.faults import list_faults
from app.api.v1.messages_stats import compute_statistics_payload
from app.api.v1.work_orders import _hydrate_work_orders
from app.core.database import get_db
from app.core.observability import record_operation_log
from app.core.security import (
    CurrentUserContext,
    DATA_SCOPE_PLATFORM,
    DATA_SCOPE_PROJECT,
    DATA_SCOPE_STATION,
    get_current_user,
    hash_password,
    require_dispatcher,
    require_platform_admin,
)
from app.models.entities import (
    AssetLedger,
    ChargingPile,
    FaultReport,
    OperationLog,
    Project,
    Role,
    RolePermission,
    ScheduledJob,
    Station,
    SysAttachment,
    SysDict,
    SysMenu,
    SysParam,
    User,
    WorkOrder,
)
from app.schemas.domain import (
    RoleCreateRequest,
    RoleUpdateRequest,
    StationLedgerUpdateRequest,
    SysParamUpdateRequest,
    UserCreateRequest,
    UserUpdateRequest,
    WorkOrderCreateRequest,
    WorkOrderUpdateRequest,
)
from app.services.export_service import build_asset_ledger_excel, build_statistics_excel
from app.services.work_order_service import (
    create_work_order_with_subtasks,
    scan_due_and_overdue_orders,
)

router = APIRouter(prefix="/admin", tags=["管理后台核心接口"])


# ============================================================
# 1. 角色管理 (Section 3.3 & 5.2: 倒序排列、复杂模糊查询、树形权限分配)
# ============================================================
@router.get("/roles")
async def list_roles(
    keyword: Optional[str] = Query(default=None),
    data_scope: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Role).order_by(desc(Role.created_at))
    if data_scope:
        stmt = stmt.where(Role.data_scope == data_scope)
    roles = (await db.execute(stmt)).scalars().all()
    perms = (await db.execute(select(RolePermission))).scalars().all()
    perm_map: dict[str, list[str]] = {}
    for rp in perms:
        perm_map.setdefault(rp.role_id, []).append(rp.permission_code)

    items = []
    for r in roles:
        if keyword:
            kw = keyword.strip().lower()
            if kw not in r.role_code.lower() and kw not in r.role_name.lower() and kw not in (r.description or "").lower():
                continue
        items.append(
            {
                "id": r.id,
                "role_code": r.role_code,
                "role_name": r.role_name,
                "data_scope": r.data_scope,
                "description": r.description or "",
                "is_system": r.is_system,
                "permission_codes": perm_map.get(r.id, []),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/roles")
async def create_role(
    req: RoleCreateRequest,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    exists = (await db.execute(select(Role).where(Role.role_code == req.role_code))).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail="角色唯一识别码已存在")
    role = Role(
        role_code=req.role_code,
        role_name=req.role_name,
        data_scope=req.data_scope,
        description=req.description,
    )
    db.add(role)
    await db.flush()
    for p in req.permission_codes:
        db.add(RolePermission(role_id=role.id, permission_code=p))
    await record_operation_log(
        db,
        log_type="operation",
        module="role",
        action=f"新增角色 {req.role_name}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=role.id,
        detail={"role_code": req.role_code, "data_scope": req.data_scope},
    )
    await db.commit()
    return {"id": role.id, "role_code": role.role_code, "role_name": role.role_name, "data_scope": role.data_scope}


@router.put("/roles/{role_id}")
async def update_role(
    role_id: str,
    req: RoleUpdateRequest,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    role = (await db.execute(select(Role).where(Role.id == role_id))).scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if req.role_name is not None:
        role.role_name = req.role_name
    if req.data_scope is not None:
        role.data_scope = req.data_scope
    if req.description is not None:
        role.description = req.description
    if req.permission_codes is not None:
        await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
        for p in req.permission_codes:
            db.add(RolePermission(role_id=role.id, permission_code=p))
    await record_operation_log(
        db,
        log_type="operation",
        module="role",
        action=f"编辑角色与权限分配 {role.role_name}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=role.id,
        detail={"permission_count": len(req.permission_codes or [])},
    )
    await db.commit()
    return {"id": role.id, "role_name": role.role_name, "data_scope": role.data_scope}


@router.delete("/roles/{role_id}")
async def delete_role(
    role_id: str,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    role = (await db.execute(select(Role).where(Role.id == role_id))).scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.is_system:
        raise HTTPException(status_code=400, detail="系统预置角色不可删除")
    await db.delete(role)
    await record_operation_log(
        db,
        log_type="operation",
        module="role",
        action=f"删除角色 {role.role_name}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=role_id,
    )
    await db.commit()
    return {"deleted": True, "id": role_id}


# ============================================================
# 2. 用户管理 (Section 3.3 & 5.2: 项目-站点联动、启用状态、微信用户审批)
# ============================================================
@router.get("/users")
async def list_users(
    keyword: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    role_id: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    _: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(User).order_by(desc(User.created_at))
    if project_id:
        stmt = stmt.where(User.project_id == project_id)
    if station_id:
        stmt = stmt.where(User.station_id == station_id)
    if role_id:
        stmt = stmt.where(User.role_id == role_id)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)

    users = (await db.execute(stmt)).scalars().all()
    proj_map = {p.id: p.project_name for p in (await db.execute(select(Project))).scalars().all()}
    st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
    role_map = {r.id: r for r in (await db.execute(select(Role))).scalars().all()}

    items = []
    for u in users:
        r = role_map.get(u.role_id) if u.role_id else None
        row = {
            "id": u.id,
            "username": u.username,
            "real_name": u.real_name,
            "phone": u.phone,
            "email": u.email or "",
            "project_id": u.project_id,
            "project_name": proj_map.get(u.project_id, "") if u.project_id else "",
            "station_id": u.station_id,
            "station_name": st_map.get(u.station_id, "") if u.station_id else "",
            "role_id": u.role_id,
            "role_name": r.role_name if r else "",
            "data_scope": r.data_scope if r else "personal",
            "is_active": u.is_active,
            "approval_status": u.approval_status,
            "shift_status": u.shift_status,
            "skills": u.skills or [],
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        if keyword:
            kw = keyword.strip().lower()
            if not (kw in row["username"].lower() or kw in row["real_name"].lower() or kw in row["phone"].lower()):
                continue
        items.append(row)
    return {"items": items, "total": len(items)}


@router.post("/users")
async def create_user(
    req: UserCreateRequest,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    exists = (await db.execute(select(User).where(User.username == req.username))).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail="用户名已存在")
    phone_exists = (await db.execute(select(User).where(User.phone == req.phone))).scalar_one_or_none()
    if phone_exists:
        raise HTTPException(status_code=400, detail="手机号已被注册")
    user = User(
        username=req.username,
        real_name=req.real_name,
        phone=req.phone,
        email=req.email,
        password_hash=hash_password(req.password),
        project_id=req.project_id,
        station_id=req.station_id,
        role_id=req.role_id,
        is_active=req.is_active,
        approval_status="approved",
        skills=req.skills,
    )
    db.add(user)
    await record_operation_log(
        db,
        log_type="operation",
        module="user",
        action=f"新增用户 {req.username}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        detail={"phone": req.phone, "project_id": req.project_id, "station_id": req.station_id},
    )
    await db.commit()
    return {"id": user.id, "username": user.username, "real_name": user.real_name}


@router.put("/users/{user_id}")
async def update_user(
    user_id: str,
    req: UserUpdateRequest,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    for field in ("real_name", "phone", "email", "project_id", "station_id", "role_id", "is_active", "approval_status", "shift_status", "skills"):
        val = getattr(req, field)
        if val is not None:
            setattr(user, field, val)
    if req.password:
        user.password_hash = hash_password(req.password)
    await record_operation_log(
        db,
        log_type="operation",
        module="user",
        action=f"更新用户信息/授权 {user.username}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=user.id,
        detail={"is_active": user.is_active, "approval_status": user.approval_status, "role_id": user.role_id},
    )
    await db.commit()
    return {"id": user.id, "username": user.username, "is_active": user.is_active, "approval_status": user.approval_status}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="默认平台管理员账号不可删除")
    await db.delete(user)
    await db.commit()
    return {"deleted": True, "id": user_id}


# ============================================================
# 3. 管理后台工单 & 故障管理 (Section 5.2)
# ============================================================
@router.post("/work-orders")
async def admin_create_work_order(
    req: WorkOrderCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo, subs, formula = await create_work_order_with_subtasks(
        db,
        order_name=req.order_name,
        order_type=req.order_type,
        project_id=req.project_id,
        station_id=req.station_id,
        station_ids=req.station_ids or [req.station_id],
        inspector_id=req.inspector_id,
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
    data = (await _hydrate_work_orders(db, [wo]))[0]
    data["subtask_formula"] = formula
    data["generated_subtasks"] = len(subs)
    return data


@router.put("/work-orders/{work_order_id}")
async def admin_update_work_order(
    work_order_id: str,
    req: WorkOrderUpdateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    for field in ("order_name", "inspector_id", "status", "time_status", "inspect_start_date", "inspect_end_date", "remark"):
        val = getattr(req, field)
        if val is not None:
            setattr(wo, field, val)
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"管理后台更新工单 {wo.order_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=wo.id,
    )
    await db.commit()
    return (await _hydrate_work_orders(db, [wo]))[0]


@router.delete("/work-orders/{work_order_id}")
async def admin_delete_work_order(
    work_order_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wo = (await db.execute(select(WorkOrder).where(WorkOrder.id == work_order_id))).scalar_one_or_none()
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    await db.delete(wo)
    await record_operation_log(
        db,
        log_type="operation",
        module="work_order",
        action=f"删除工单 {wo.order_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=work_order_id,
    )
    await db.commit()
    return {"deleted": True, "id": work_order_id}


@router.get("/faults")
async def admin_list_faults(
    tab: str = Query(default="all"),
    keyword: Optional[str] = Query(default=None),
    fault_level: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await list_faults(tab=tab, keyword=keyword, fault_level=fault_level, current_user=current_user, db=db)


@router.put("/faults/{fault_id}")
async def admin_update_fault(
    fault_id: str,
    fault_level: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fr = (await db.execute(select(FaultReport).where(FaultReport.id == fault_id))).scalar_one_or_none()
    if not fr:
        raise HTTPException(status_code=404, detail="故障记录不存在")
    if fault_level:
        fr.fault_level = fault_level
    if status:
        fr.status = status
    await record_operation_log(
        db,
        log_type="operation",
        module="fault",
        action=f"管理后台更新故障 {fr.fault_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=fr.id,
    )
    await db.commit()
    return {"id": fr.id, "fault_no": fr.fault_no, "fault_level": fr.fault_level, "status": fr.status}


# ============================================================
# 4. 台账管理与二期扩展字段 (Section 3.7, 3.10, 5.2)
# ============================================================
async def _query_assets(
    db: AsyncSession,
    keyword: Optional[str] = None,
    project_id: Optional[str] = None,
    station_id: Optional[str] = None,
):
    proj_map = {p.id: p.project_name for p in (await db.execute(select(Project))).scalars().all()}
    st_stmt = select(Station)
    if project_id:
        st_stmt = st_stmt.where(Station.project_id == project_id)
    if station_id:
        st_stmt = st_stmt.where(Station.id == station_id)
    stations = (await db.execute(st_stmt)).scalars().all()
    st_map = {s.id: s for s in stations}

    pile_stmt = select(ChargingPile)
    if project_id:
        pile_stmt = pile_stmt.where(ChargingPile.project_id == project_id)
    if station_id:
        pile_stmt = pile_stmt.where(ChargingPile.station_id == station_id)
    piles = (await db.execute(pile_stmt)).scalars().all()

    station_rows = [
        {
            "id": s.id,
            "project_id": s.project_id,
            "project_name": proj_map.get(s.project_id, ""),
            "station_code": s.station_code,
            "station_name": s.station_name,
            "address": s.address,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "terrain_type": s.terrain_type,
            "pile_count": s.pile_count,
            "gun_count": s.gun_count,
            "extinguisher_status": s.extinguisher_status,
            "extinguisher_items": s.extinguisher_items or [],
            "camera_dome_count": s.camera_dome_count,
            "camera_bullet_count": s.camera_bullet_count,
            "camera_password": s.camera_password,
            "storage_capacity_kwh": s.storage_capacity_kwh,
            "status": s.status,
        }
        for s in stations
    ]
    pile_rows = [
        {
            "id": p.id,
            "project_id": p.project_id,
            "project_name": proj_map.get(p.project_id, ""),
            "station_id": p.station_id,
            "station_name": st_map[p.station_id].station_name if p.station_id in st_map else "",
            "asset_code": p.asset_code,
            "pile_name": p.pile_name,
            "pile_type": p.pile_type,
            "rated_power_kw": p.rated_power_kw,
            "gun_count": p.gun_count,
            "manufacturer": p.manufacturer,
            "model_no": p.model_no,
            "status": p.status,
            "last_maintain_date": str(p.last_maintain_date) if p.last_maintain_date else None,
        }
        for p in piles
    ]
    if keyword:
        kw = keyword.strip().lower()
        station_rows = [
            s for s in station_rows
            if kw in s["station_code"].lower() or kw in s["station_name"].lower() or kw in s["address"].lower()
        ]
        pile_rows = [
            p for p in pile_rows
            if kw in p["asset_code"].lower() or kw in p["pile_name"].lower() or kw in p["station_name"].lower()
        ]
    return station_rows, pile_rows


@router.get("/assets")
async def get_assets(
    ledger_type: str = Query(default="all", pattern="^(all|station|pile)$"),
    keyword: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    eff_proj = project_id
    eff_station = station_id
    if current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        eff_proj = current_user.project_id
    elif current_user.data_scope in (DATA_SCOPE_STATION, "personal") and current_user.station_id:
        eff_station = current_user.station_id
    station_rows, pile_rows = await _query_assets(db, keyword, eff_proj, eff_station)
    return {
        "stations": station_rows if ledger_type in ("all", "station") else [],
        "piles": pile_rows if ledger_type in ("all", "pile") else [],
        "summary": {
            "station_total": len(station_rows),
            "pile_total": len(pile_rows),
            "total_guns": sum(s["gun_count"] for s in station_rows),
            "total_cameras": sum(s["camera_dome_count"] + s["camera_bullet_count"] for s in station_rows),
        },
    }


@router.get("/staff-options")
async def list_staff_options(
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """供排班与指派下拉框使用：按当前用户管辖范围列出在岗运维人员及当前手头工单数。"""
    stmt = select(User).where(User.is_active == True)  # noqa: E712
    eff_proj = project_id
    eff_station = station_id
    if current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        eff_proj = current_user.project_id
    elif current_user.data_scope == DATA_SCOPE_STATION and current_user.station_id:
        eff_station = current_user.station_id

    if eff_proj:
        stmt = stmt.where(User.project_id == eff_proj)
    if eff_station:
        stmt = stmt.where(User.station_id == eff_station)

    users = (await db.execute(stmt)).scalars().all()
    st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
    role_map = {r.id: r for r in (await db.execute(select(Role))).scalars().all()}
    active_orders = (
        await db.execute(select(WorkOrder).where(WorkOrder.status.in_(["待接单", "待完成"])))
    ).scalars().all()
    load_map: dict[str, int] = {}
    for o in active_orders:
        if o.inspector_id:
            load_map[o.inspector_id] = load_map.get(o.inspector_id, 0) + 1

    items = []
    for u in users:
        r = role_map.get(u.role_id) if u.role_id else None
        # Only list field engineers (exclude platform/project desk admins from field dispatch dropdowns)
        if r and r.data_scope in (DATA_SCOPE_PLATFORM, DATA_SCOPE_PROJECT):
            continue
        items.append(
            {
                "id": u.id,
                "username": u.username,
                "real_name": u.real_name,
                "phone": u.phone,
                "project_id": u.project_id,
                "station_id": u.station_id,
                "station_name": st_map.get(u.station_id, "") if u.station_id else "",
                "role_name": r.role_name if r else "",
                "data_scope": r.data_scope if r else "personal",
                "shift_status": u.shift_status,
                "skills": u.skills or [],
                "active_order_count": load_map.get(u.id, 0),
            }
        )
    items.sort(key=lambda x: (x["shift_status"] != "on_duty", x["active_order_count"], x["username"]))
    return {"items": items}


@router.get("/stations/{station_id}/panorama")
async def get_station_panorama(
    station_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """站台全景视角：站长是谁、有哪些员工、每台充电桩状态格子、该站谁接了哪几单。"""
    st = (await db.execute(select(Station).where(Station.id == station_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="站点不存在")
    if current_user.data_scope == DATA_SCOPE_STATION and current_user.station_id and st.id != current_user.station_id:
        raise HTTPException(status_code=403, detail="无权查看其他站台数据")
    if current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id and st.project_id != current_user.project_id:
        raise HTTPException(status_code=403, detail="无权查看其他项目站台数据")

    proj = (await db.execute(select(Project).where(Project.id == st.project_id))).scalar_one_or_none()
    piles = (await db.execute(select(ChargingPile).where(ChargingPile.station_id == st.id))).scalars().all()
    users = (await db.execute(select(User).where(User.station_id == st.id, User.is_active == True))).scalars().all()  # noqa: E712
    role_map = {r.id: r for r in (await db.execute(select(Role))).scalars().all()}
    orders = (
        await db.execute(select(WorkOrder).where(WorkOrder.station_id == st.id).order_by(desc(WorkOrder.created_at)).limit(20))
    ).scalars().all()
    faults = (
        await db.execute(select(FaultReport).where(FaultReport.station_id == st.id).order_by(desc(FaultReport.created_at)).limit(10))
    ).scalars().all()

    all_users_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    active_by_user: dict[str, int] = {}
    for o in orders:
        if o.inspector_id and o.status in ("待接单", "待完成"):
            active_by_user[o.inspector_id] = active_by_user.get(o.inspector_id, 0) + 1

    managers = []
    engineers = []
    for u in users:
        r = role_map.get(u.role_id) if u.role_id else None
        entry = {
            "id": u.id,
            "username": u.username,
            "real_name": u.real_name,
            "phone": u.phone,
            "role_name": r.role_name if r else "",
            "shift_status": u.shift_status,
            "skills": u.skills or [],
            "active_order_count": active_by_user.get(u.id, 0),
        }
        if r and r.data_scope in (DATA_SCOPE_STATION, DATA_SCOPE_PROJECT, DATA_SCOPE_PLATFORM):
            managers.append(entry)
        else:
            engineers.append(entry)

    return {
        "station": {
            "id": st.id,
            "station_code": st.station_code,
            "station_name": st.station_name,
            "project_name": proj.project_name if proj else "",
            "address": st.address,
            "terrain_type": st.terrain_type,
            "pile_count": st.pile_count,
            "gun_count": st.gun_count,
            "extinguisher_status": st.extinguisher_status,
            "extinguisher_items": st.extinguisher_items or [],
            "camera_dome_count": st.camera_dome_count,
            "camera_bullet_count": st.camera_bullet_count,
        },
        "managers": managers,
        "engineers": engineers,
        "piles": [
            {
                "id": p.id,
                "asset_code": p.asset_code,
                "pile_name": p.pile_name,
                "pile_type": p.pile_type,
                "rated_power_kw": p.rated_power_kw,
                "gun_count": p.gun_count,
                "status": p.status,
            }
            for p in piles
        ],
        "work_orders": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "order_name": o.order_name,
                "order_type": o.order_type,
                "status": o.status,
                "time_status": o.time_status,
                "inspector_name": all_users_map[o.inspector_id].real_name if o.inspector_id in all_users_map else "未指派",
                "inspect_date": f"{o.inspect_start_date} ~ {o.inspect_end_date}",
            }
            for o in orders
        ],
        "faults": [
            {
                "id": f.id,
                "fault_no": f.fault_no,
                "pile_asset_code": f.pile_asset_code,
                "fault_level": f.fault_level,
                "status": f.status,
                "description": f.description,
            }
            for f in faults
        ],
    }


@router.put("/assets/stations/{station_id}")
async def update_station_phase2_fields(
    station_id: str,
    req: StationLedgerUpdateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.10 二期扩展：充电枪数量、灭火器('无'/单瓶动态规格与生产日期)、摄像头(球机数/枪机数/监控密码)."""
    st = (await db.execute(select(Station).where(Station.id == station_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="站点不存在")

    for field in ("station_name", "address", "latitude", "longitude", "terrain_type", "gun_count", "camera_dome_count", "camera_bullet_count", "camera_password"):
        val = getattr(req, field)
        if val is not None:
            setattr(st, field, val)

    if req.extinguisher_status is not None:
        st.extinguisher_status = req.extinguisher_status
        if req.extinguisher_status == "无":
            st.extinguisher_items = []
    if req.extinguisher_items is not None and st.extinguisher_status != "无":
        st.extinguisher_items = [item.model_dump() for item in req.extinguisher_items]

    # Sync asset_ledger table
    ledgers = (
        await db.execute(select(AssetLedger).where(AssetLedger.station_id == station_id))
    ).scalars().all()
    for ldg in ledgers:
        if ldg.ledger_type == "station":
            ldg.gun_count = st.gun_count
        ldg.extinguisher_status = st.extinguisher_status
        ldg.extinguisher_details = st.extinguisher_items
        ldg.camera_dome_count = st.camera_dome_count
        ldg.camera_bullet_count = st.camera_bullet_count
        ldg.camera_password = st.camera_password

    await record_operation_log(
        db,
        log_type="operation",
        module="asset_ledger",
        action=f"更新站点台账与二期扩展字段 {st.station_name}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=st.id,
        detail={
            "gun_count": st.gun_count,
            "extinguisher_status": st.extinguisher_status,
            "extinguisher_count": len(st.extinguisher_items or []),
            "camera_dome_count": st.camera_dome_count,
            "camera_bullet_count": st.camera_bullet_count,
        },
    )
    await db.commit()
    return {
        "id": st.id,
        "station_name": st.station_name,
        "gun_count": st.gun_count,
        "extinguisher_status": st.extinguisher_status,
        "extinguisher_items": st.extinguisher_items,
        "camera_dome_count": st.camera_dome_count,
        "camera_bullet_count": st.camera_bullet_count,
        "camera_password": st.camera_password,
    }


@router.get("/assets/export")
async def export_assets_excel(
    keyword: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stations, piles = await _query_assets(db, keyword, project_id, station_id)
    data = build_asset_ledger_excel(stations, piles)
    filename = quote(f"充电桩与站台台账_{datetime.utcnow().strftime('%Y%m%d')}.xlsx")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ============================================================
# 5. 统计报表 & 导出 (Section 5.2)
# ============================================================
@router.get("/reports/statistics")
async def admin_statistics(
    year_month: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await compute_statistics_payload(db, current_user, year_month, project_id, station_id)


@router.get("/reports/export")
async def admin_export_statistics(
    year_month: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stats = await compute_statistics_payload(db, current_user, year_month, project_id, station_id)
    content = build_statistics_excel(stats)
    filename = quote(f"运维统计报表_{year_month or 'all'}.xlsx")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ============================================================
# 6. 系统管理：菜单树/字典/规则参数热更新/审计日志/定时任务/主数据
# ============================================================
@router.get("/system/menus")
async def get_menu_tree(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    menus = (await db.execute(select(SysMenu).order_by(SysMenu.sort_order))).scalars().all()
    nodes = {
        m.id: {
            "id": m.id,
            "parent_id": m.parent_id,
            "title": m.menu_name,
            "key": m.permission_code,
            "permission_code": m.permission_code,
            "route_path": m.route_path,
            "menu_type": m.menu_type,
            "children": [],
        }
        for m in menus
    }
    roots = []
    for n in nodes.values():
        if n["parent_id"] and n["parent_id"] in nodes:
            nodes[n["parent_id"]]["children"].append(n)
        else:
            roots.append(n)
    return {"tree": roots}


@router.get("/system/dicts")
async def list_dicts(
    dict_type: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SysDict).order_by(SysDict.dict_type, SysDict.sort_order)
    if dict_type:
        stmt = stmt.where(SysDict.dict_type == dict_type)
    rows = (await db.execute(stmt)).scalars().all()
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r.dict_type, []).append(
            {"id": r.id, "label": r.dict_label, "value": r.dict_value, "sort_order": r.sort_order}
        )
    return {"dicts": grouped}


@router.get("/system/params")
async def list_params(
    category: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SysParam).order_by(SysParam.category, SysParam.param_key)
    if category:
        stmt = stmt.where(SysParam.category == category)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "param_key": p.param_key,
                "param_name": p.param_name,
                "param_value": p.param_value,
                "rule_version": p.rule_version,
                "category": p.category,
                "description": p.description,
                "updated_by": p.updated_by,
                "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            }
            for p in rows
        ]
    }


@router.put("/system/params/{param_key}")
async def update_param_hot_reload(
    param_key: str,
    req: SysParamUpdateRequest,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    """Section 9.3: 工单规则、巡检频率、报告周期、AI开关走数据库热更新，并记录规则变更日志。"""
    p = (await db.execute(select(SysParam).where(SysParam.param_key == param_key))).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="系统参数不存在")
    old_val = p.param_value
    old_ver = p.rule_version
    p.param_value = req.param_value
    if req.description is not None:
        p.description = req.description
    if req.bump_version:
        parts = (p.rule_version or "v1.0.0").lstrip("v").split(".")
        try:
            major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2]) + 1
            p.rule_version = f"v{major}.{minor}.{patch}"
        except Exception:
            p.rule_version = f"v1.0.{int(datetime.utcnow().timestamp()) % 1000}"
    p.updated_by = current_user.username

    await record_operation_log(
        db,
        log_type="rule_change",
        module="rule_center",
        action=f"热更新配置 {p.param_name} ({old_ver} -> {p.rule_version})",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=param_key,
        detail={"old_version": old_ver, "new_version": p.rule_version, "old_value": old_val, "new_value": req.param_value},
    )
    await db.commit()
    return {
        "param_key": p.param_key,
        "rule_version": p.rule_version,
        "param_value": p.param_value,
        "updated_by": p.updated_by,
    }


@router.get("/system/logs")
async def list_audit_logs(
    log_type: Optional[str] = Query(default=None),
    module: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(OperationLog).order_by(desc(OperationLog.created_at)).limit(limit)
    if log_type:
        stmt = stmt.where(OperationLog.log_type == log_type)
    if module:
        stmt = stmt.where(OperationLog.module == module)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "log_type": r.log_type,
                "module": r.module,
                "action": r.action,
                "operator_name": r.operator_name,
                "target_id": r.target_id,
                "detail": r.detail,
                "ip_address": r.ip_address,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/system/jobs")
async def list_scheduled_jobs(
    _: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(ScheduledJob).order_by(ScheduledJob.job_code))).scalars().all()
    return {
        "items": [
            {
                "id": j.id,
                "job_code": j.job_code,
                "job_name": j.job_name,
                "cron_expr": j.cron_expr,
                "handler_name": j.handler_name,
                "is_enabled": j.is_enabled,
                "last_run_at": j.last_run_at.isoformat() if j.last_run_at else None,
                "last_status": j.last_status,
                "last_result": j.last_result or {},
            }
            for j in rows
        ]
    }


@router.post("/system/jobs/{job_code}/run")
async def run_scheduled_job_now(
    job_code: str,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    job = (await db.execute(select(ScheduledJob).where(ScheduledJob.job_code == job_code))).scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="定时任务不存在")

    if job_code == "JOB_OVERDUE_SCAN":
        result = await scan_due_and_overdue_orders(db)
    else:
        from app.agents.multi_agents import report_orchestrator_agent

        rtype = "daily" if "DAILY" in job_code else ("weekly" if "WEEKLY" in job_code else "monthly")
        rep = await report_orchestrator_agent.generate_and_save_report(
            db,
            report_type=rtype,
            created_by=current_user.id,
            push_channels=["in_app", "feishu"],
        )
        result = {"report_id": rep["id"], "report_no": rep["report_no"], "report_type": rtype}

    job.last_run_at = datetime.utcnow()
    job.last_status = "success"
    job.last_result = result
    await db.commit()
    return {"job_code": job.job_code, "status": "success", "result": result}


@router.get("/system/attachments")
async def list_attachments(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(SysAttachment).order_by(desc(SysAttachment.created_at)).limit(100))).scalars().all()
    return {
        "items": [
            {
                "id": a.id,
                "file_name": a.file_name,
                "file_url": a.file_url,
                "content_type": a.content_type,
                "file_size": a.file_size,
                "biz_type": a.biz_type,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ]
    }


@router.get("/projects")
async def list_projects(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Project).order_by(Project.project_code)
    if current_user.data_scope in (DATA_SCOPE_PROJECT, DATA_SCOPE_STATION, "personal") and current_user.project_id:
        stmt = stmt.where(Project.id == current_user.project_id)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "project_code": p.project_code,
                "project_name": p.project_name,
                "region": p.region,
                "manager_name": p.manager_name,
                "status": p.status,
            }
            for p in rows
        ]
    }


@router.get("/stations")
async def list_stations(
    project_id: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    eff_proj = project_id
    eff_station = None
    if current_user.data_scope == DATA_SCOPE_PROJECT and current_user.project_id:
        eff_proj = current_user.project_id
    elif current_user.data_scope in (DATA_SCOPE_STATION, "personal") and current_user.station_id:
        eff_station = current_user.station_id
    station_rows, _ = await _query_assets(db, project_id=eff_proj, station_id=eff_station)
    return {"items": station_rows}


@router.post("/stations")
async def create_station(
    payload: dict,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    """平台管理员新增站点建档。"""
    project_id = payload.get("project_id")
    station_name = (payload.get("station_name") or "").strip()
    if not project_id or not station_name:
        raise HTTPException(status_code=400, detail="请填写所属项目与站点名称")
    cnt = len((await db.execute(select(Station))).scalars().all())
    scode = payload.get("station_code") or f"ST-NEW-{cnt + 1:03d}"
    st = Station(
        project_id=project_id,
        station_code=scode,
        station_name=station_name,
        address=payload.get("address", ""),
        latitude=float(payload.get("latitude", 31.22)),
        longitude=float(payload.get("longitude", 121.48)),
        terrain_type=payload.get("terrain_type", "城区平地"),
        pile_count=int(payload.get("pile_count", 0)),
        gun_count=int(payload.get("gun_count", 0)),
        extinguisher_status=payload.get("extinguisher_status", "有"),
        extinguisher_items=payload.get("extinguisher_items", []),
        camera_dome_count=int(payload.get("camera_dome_count", 1)),
        camera_bullet_count=int(payload.get("camera_bullet_count", 2)),
        camera_password=payload.get("camera_password", ""),
    )
    db.add(st)
    await db.flush()
    db.add(
        AssetLedger(
            ledger_type="station",
            project_id=st.project_id,
            station_id=st.id,
            asset_code=st.station_code,
            asset_name=st.station_name,
            gun_count=st.gun_count,
            extinguisher_status=st.extinguisher_status,
            extinguisher_details=st.extinguisher_items,
            camera_dome_count=st.camera_dome_count,
            camera_bullet_count=st.camera_bullet_count,
            camera_password=st.camera_password,
        )
    )
    await record_operation_log(
        db, log_type="operation", module="asset_ledger", action=f"新增站点 {st.station_name}",
        operator_id=current_user.id, operator_name=current_user.real_name, target_id=st.id,
    )
    await db.commit()
    return {"id": st.id, "station_code": st.station_code, "station_name": st.station_name}


@router.post("/piles")
async def create_charging_pile(
    payload: dict,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    """平台管理员新增充电桩建档并自动同步站点桩数与充电枪数。"""
    station_id = payload.get("station_id")
    pile_name = (payload.get("pile_name") or "").strip()
    st = (await db.execute(select(Station).where(Station.id == station_id))).scalar_one_or_none()
    if not st or not pile_name:
        raise HTTPException(status_code=400, detail="请选择站点并填写充电桩名称")
    cnt = len((await db.execute(select(ChargingPile))).scalars().all())
    acode = payload.get("asset_code") or f"PILE-NEW-{cnt + 1:03d}"
    gun_cnt = int(payload.get("gun_count", 2))
    pile = ChargingPile(
        project_id=st.project_id,
        station_id=st.id,
        asset_code=acode,
        pile_name=pile_name,
        pile_type=payload.get("pile_type", "直流快充桩"),
        rated_power_kw=float(payload.get("rated_power_kw", 120.0)),
        gun_count=gun_cnt,
        manufacturer=payload.get("manufacturer", "华为数字能源"),
        model_no=payload.get("model_no", "DC-120K"),
        status="online",
    )
    db.add(pile)
    st.pile_count = (st.pile_count or 0) + 1
    st.gun_count = (st.gun_count or 0) + gun_cnt
    await db.flush()
    db.add(
        AssetLedger(
            ledger_type="pile",
            project_id=st.project_id,
            station_id=st.id,
            pile_id=pile.id,
            asset_code=pile.asset_code,
            asset_name=pile.pile_name,
            gun_count=gun_cnt,
            extinguisher_status=st.extinguisher_status,
            extinguisher_details=st.extinguisher_items,
            camera_dome_count=st.camera_dome_count,
            camera_bullet_count=st.camera_bullet_count,
            camera_password=st.camera_password,
        )
    )
    await record_operation_log(
        db, log_type="operation", module="asset_ledger", action=f"新增充电桩 {pile.pile_name}",
        operator_id=current_user.id, operator_name=current_user.real_name, target_id=pile.id,
    )
    await db.commit()
    return {"id": pile.id, "asset_code": pile.asset_code, "pile_name": pile.pile_name}


# ============================================================
# 7. 五类工单专属巡检模板热配置接口 (巡视/特巡/消缺/设备检查/其他)
# ============================================================
@router.get("/inspection-templates")
async def list_inspection_templates(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.inspection_templates import TEMPLATE_ORDER, load_all_inspection_templates

    templates, version = await load_all_inspection_templates(db)
    ordered = [templates[k] for k in TEMPLATE_ORDER if k in templates]
    return {"rule_version": version, "items": ordered}


@router.put("/inspection-templates/{order_type}")
async def update_inspection_template(
    order_type: str,
    payload: dict,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    from app.services.inspection_templates import TEMPLATE_ORDER, load_all_inspection_templates

    if order_type not in TEMPLATE_ORDER:
        raise HTTPException(status_code=400, detail=f"不支持的工单类型：{order_type}")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise HTTPException(status_code=400, detail="至少保留 1 条巡检检查项")

    cleaned_items = []
    for it in raw_items:
        name = str(it.get("item_name") or "").strip()
        if not name:
            continue
        cleaned_items.append(
            {
                "category": str(it.get("category") or "通用检查").strip(),
                "item_name": name,
                "check_standard": str(it.get("check_standard") or "符合运维规范").strip(),
                "require_photo": bool(it.get("require_photo", False)),
            }
        )
    if not cleaned_items:
        raise HTTPException(status_code=400, detail="请至少填写 1 条有效的检查项名称")

    templates, _ = await load_all_inspection_templates(db)
    templates[order_type] = {
        "order_type": order_type,
        "template_name": str(payload.get("template_name") or templates[order_type]["template_name"]).strip(),
        "description": str(payload.get("description") or templates[order_type].get("description", "")).strip(),
        "items": cleaned_items,
    }

    param = (await db.execute(select(SysParam).where(SysParam.param_key == "inspection_templates"))).scalar_one_or_none()
    if not param:
        param = SysParam(
            param_key="inspection_templates",
            param_name="五类工单专属巡检检查模板",
            param_value=templates,
            rule_version="v1.0.1",
            category="rule",
            description="巡视/特巡/消缺/设备检查/其他五类工单的现场检查项、判定标准与必拍配置",
            updated_by=current_user.username,
        )
        db.add(param)
    else:
        param.param_value = templates
        parts = (param.rule_version or "v1.0.0").lstrip("v").split(".")
        try:
            param.rule_version = f"v{int(parts[0])}.{int(parts[1])}.{int(parts[2]) + 1}"
        except Exception:
            param.rule_version = f"v1.0.{int(datetime.utcnow().timestamp()) % 1000}"
        param.updated_by = current_user.username

    await record_operation_log(
        db,
        log_type="rule_change",
        module="inspection_template",
        action=f"更新「{order_type}」巡检模板（共 {len(cleaned_items)} 项，版本 {param.rule_version}）",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=order_type,
        detail={"item_count": len(cleaned_items), "rule_version": param.rule_version},
    )
    await db.commit()
    return {"order_type": order_type, "rule_version": param.rule_version, "template": templates[order_type]}


@router.post("/inspection-templates/{order_type}/reset")
async def reset_inspection_template(
    order_type: str,
    current_user: CurrentUserContext = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    import copy
    from app.services.inspection_templates import DEFAULT_INSPECTION_TEMPLATES, TEMPLATE_ORDER

    if order_type not in TEMPLATE_ORDER:
        raise HTTPException(status_code=400, detail=f"不支持的工单类型：{order_type}")
    default_tpl = copy.deepcopy(DEFAULT_INSPECTION_TEMPLATES[order_type])
    return await update_inspection_template(order_type, default_tpl, current_user, db)
