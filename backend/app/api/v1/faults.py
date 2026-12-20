from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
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
)
from app.models.entities import (
    ChargingPile,
    FaultReport,
    FaultVerification,
    Project,
    Station,
    User,
)
from app.schemas.domain import FaultReportCreateRequest, FaultVerifyRequest
from app.services.work_order_service import create_work_order_with_subtasks

router = APIRouter(tags=["故障管理"])


def _apply_fault_scope(stmt, user: CurrentUserContext):
    if user.data_scope == DATA_SCOPE_PLATFORM:
        return stmt
    if user.data_scope == DATA_SCOPE_PROJECT and user.project_id:
        return stmt.where(FaultReport.project_id == user.project_id)
    if user.data_scope == DATA_SCOPE_STATION and user.station_id:
        return stmt.where(FaultReport.station_id == user.station_id)
    if user.data_scope == DATA_SCOPE_PERSONAL:
        return stmt.where(FaultReport.reporter_id == user.id)
    return stmt


@router.get("/faults/cascade")
async def get_fault_cascade_options(
    keyword: Optional[str] = Query(default=None, description="模糊搜索桩资产码或站点名称"),
    project_id: Optional[str] = Query(default=None),
    station_id: Optional[str] = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.5: 级联下拉框联动项目与站点名称展示充电桩资产码，支持模糊查询。"""
    projects = (await db.execute(select(Project))).scalars().all()
    st_stmt = select(Station)
    if project_id:
        st_stmt = st_stmt.where(Station.project_id == project_id)
    stations = (await db.execute(st_stmt)).scalars().all()

    pile_stmt = select(ChargingPile)
    if project_id:
        pile_stmt = pile_stmt.where(ChargingPile.project_id == project_id)
    if station_id:
        pile_stmt = pile_stmt.where(ChargingPile.station_id == station_id)
    piles = (await db.execute(pile_stmt)).scalars().all()

    if keyword:
        kw = keyword.strip().lower()
        piles = [p for p in piles if kw in p.asset_code.lower() or kw in p.pile_name.lower()]

    return {
        "projects": [{"id": p.id, "project_code": p.project_code, "project_name": p.project_name} for p in projects],
        "stations": [
            {"id": s.id, "project_id": s.project_id, "station_code": s.station_code, "station_name": s.station_name}
            for s in stations
        ],
        "piles": [
            {
                "id": p.id,
                "project_id": p.project_id,
                "station_id": p.station_id,
                "asset_code": p.asset_code,
                "pile_name": p.pile_name,
                "pile_type": p.pile_type,
                "gun_count": p.gun_count,
                "status": p.status,
            }
            for p in piles
        ],
    }


@router.get("/faults")
async def list_faults(
    tab: str = Query(default="all", pattern="^(all|pending|verified|draft)$"),
    keyword: Optional[str] = Query(default=None, description="站点名称/桩资产码/故障编号模糊搜索"),
    fault_level: Optional[str] = Query(default=None),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.5 & 5.1: 故障首页（累计已上报/已核查/待核查 + 模糊搜索 + Tab筛选 + 卡片信息）."""
    stmt = _apply_fault_scope(select(FaultReport), current_user).order_by(desc(FaultReport.created_at))
    faults = (await db.execute(stmt)).scalars().all()

    proj_map = {p.id: p for p in (await db.execute(select(Project))).scalars().all()}
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    pile_map = {p.id: p for p in (await db.execute(select(ChargingPile))).scalars().all()}
    user_map = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    verifs = (await db.execute(select(FaultVerification).order_by(desc(FaultVerification.created_at)))).scalars().all()
    verif_by_fault: dict[str, list[dict]] = {}
    for v in verifs:
        verif_by_fault.setdefault(v.fault_id, []).append(
            {
                "id": v.id,
                "verifier_name": user_map[v.verifier_id].real_name if v.verifier_id in user_map else "",
                "verify_status": v.verify_status,
                "verify_level": v.verify_level,
                "verify_desc": v.verify_desc,
                "images": v.images or [],
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
        )

    all_items = []
    for f in faults:
        st = st_map.get(f.station_id)
        pj = proj_map.get(f.project_id) if f.project_id else None
        pile = pile_map.get(f.pile_id) if f.pile_id else None
        rep = user_map.get(f.reporter_id) if f.reporter_id else None
        all_items.append(
            {
                "id": f.id,
                "fault_no": f.fault_no,
                "project_id": f.project_id,
                "project_name": pj.project_name if pj else "",
                "station_id": f.station_id,
                "station_name": st.station_name if st else "",
                "pile_id": f.pile_id,
                "pile_asset_code": f.pile_asset_code or (pile.asset_code if pile else ""),
                "pile_name": pile.pile_name if pile else "",
                "reporter_id": f.reporter_id,
                "reporter_name": rep.real_name if rep else "",
                "fault_level": f.fault_level,
                "fault_category": f.fault_category,
                "description": f.description,
                "images": f.images or [],
                "status": f.status,
                "verifications": verif_by_fault.get(f.id, []),
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
        )

    reported_total = sum(1 for x in all_items if x["status"] != "待上报")
    verified_count = sum(1 for x in all_items if x["status"] in ("核查通过", "核查驳回"))
    pending_count = sum(1 for x in all_items if x["status"] == "待核查")
    draft_count = sum(1 for x in all_items if x["status"] == "待上报")

    filtered = all_items
    if tab == "pending":
        filtered = [x for x in filtered if x["status"] == "待核查"]
    elif tab == "verified":
        filtered = [x for x in filtered if x["status"] in ("核查通过", "核查驳回")]
    elif tab == "draft":
        filtered = [x for x in filtered if x["status"] == "待上报"]

    if fault_level:
        filtered = [x for x in filtered if x["fault_level"] == fault_level]

    if keyword:
        kw = keyword.strip().lower()
        filtered = [
            x for x in filtered
            if kw in x["station_name"].lower()
            or kw in x["pile_asset_code"].lower()
            or kw in x["fault_no"].lower()
            or kw in x["description"].lower()
        ]

    return {
        "summary": {
            "reported_total": reported_total,
            "verified_count": verified_count,
            "pending_count": pending_count,
            "draft_count": draft_count,
        },
        "items": filtered,
    }


@router.post("/faults/report")
async def report_fault(
    req: FaultReportCreateRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.5 & 5.1: 故障上报（支持保存草稿 待上报 / 确认上报 待核查）."""
    st = (await db.execute(select(Station).where(Station.id == req.station_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="目标站点不存在")

    pile = None
    if req.pile_id:
        pile = (await db.execute(select(ChargingPile).where(ChargingPile.id == req.pile_id))).scalar_one_or_none()
    asset_code = req.pile_asset_code or (pile.asset_code if pile else "")
    target_status = "待上报" if req.save_as_draft else "待核查"

    if req.id:
        existing = (await db.execute(select(FaultReport).where(FaultReport.id == req.id))).scalar_one_or_none()
        if not existing:
            raise HTTPException(status_code=404, detail="草稿记录不存在")
        existing.project_id = req.project_id or st.project_id
        existing.station_id = req.station_id
        existing.pile_id = req.pile_id
        existing.pile_asset_code = asset_code
        existing.fault_level = req.fault_level
        existing.fault_category = req.fault_category
        existing.description = req.description
        existing.images = req.images
        existing.status = target_status
        fr = existing
    else:
        cnt = (await db.execute(select(func.count(FaultReport.id)))).scalar() or 0
        fr = FaultReport(
            fault_no=f"FLT-{datetime.utcnow().strftime('%Y%m%d')}-{cnt + 1:04d}",
            project_id=req.project_id or st.project_id,
            station_id=req.station_id,
            pile_id=req.pile_id,
            pile_asset_code=asset_code,
            reporter_id=current_user.id,
            fault_level=req.fault_level,
            fault_category=req.fault_category,
            description=req.description,
            images=req.images,
            status=target_status,
        )
        db.add(fr)

    if pile and not req.save_as_draft and req.fault_level in ("严重", "危急"):
        pile.status = "fault"

    await record_operation_log(
        db,
        log_type="operation",
        module="fault",
        action=f"{'保存故障草稿' if req.save_as_draft else '确认上报故障'} {fr.fault_no}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=fr.id,
        detail={"fault_level": fr.fault_level, "status": fr.status, "pile_asset_code": asset_code},
    )
    await db.commit()
    return {
        "id": fr.id,
        "fault_no": fr.fault_no,
        "status": fr.status,
        "fault_level": fr.fault_level,
        "pile_asset_code": fr.pile_asset_code,
    }


@router.post("/faults/verify")
async def verify_fault(
    req: FaultVerifyRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.5 & 5.1: 故障核查录入（核查状态/核查等级/核查描述/多图上传/可选闭环生成消缺工单）."""
    fr = (await db.execute(select(FaultReport).where(FaultReport.id == req.fault_id))).scalar_one_or_none()
    if not fr:
        raise HTTPException(status_code=404, detail="故障记录不存在")

    fr.status = req.verify_status
    fr.fault_level = req.verify_level
    fv = FaultVerification(
        fault_id=fr.id,
        verifier_id=current_user.id,
        verify_status=req.verify_status,
        verify_level=req.verify_level,
        verify_desc=req.verify_desc,
        images=req.images,
    )
    db.add(fv)

    created_wo_no = None
    created_wo_id = None
    if req.verify_status == "核查通过" and req.auto_create_work_order:
        today = date.today()
        wo, _, _ = await create_work_order_with_subtasks(
            db,
            order_name=f"【故障消缺】{fr.pile_asset_code or fr.fault_no} {fr.fault_category}",
            order_type="消缺",
            project_id=fr.project_id or "",
            station_id=fr.station_id,
            station_ids=[fr.station_id],
            inspector_id=None,  # 生成「待派单」消缺工单，交由管理员点击「AI 一键派单」择优派人
            inspect_start_date=today,
            inspect_end_date=today + timedelta(days=1 if req.verify_level == "危急" else 3),
            inspect_frequency="日",
            inspect_cycle_count=1,
            inspect_count=1,
            time_status="紧急" if req.verify_level in ("严重", "危急") else "正常",
            remark=f"由故障核查通过自动生成待派消缺工单：{req.verify_desc}",
            source_fault_id=fr.id,
            created_by=current_user.id,
            operator_name=current_user.real_name,
        )
        created_wo_no = wo.order_no
        created_wo_id = wo.id

    await record_operation_log(
        db,
        log_type="operation",
        module="fault",
        action=f"核查故障 {fr.fault_no}: {req.verify_status}",
        operator_id=current_user.id,
        operator_name=current_user.real_name,
        target_id=fr.id,
        detail={"verify_level": req.verify_level, "auto_work_order": created_wo_no},
    )
    await db.commit()
    return {
        "fault_id": fr.id,
        "fault_no": fr.fault_no,
        "status": fr.status,
        "verify_level": fr.fault_level,
        "verification_id": fv.id,
        "created_work_order_id": created_wo_id,
        "created_work_order_no": created_wo_no,
    }


@router.get("/faults/{fault_id}")
async def get_fault_detail(
    fault_id: str,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    listing = await list_faults(tab="all", keyword=None, fault_level=None, current_user=current_user, db=db)
    for item in listing["items"]:
        if item["id"] == fault_id:
            return item
    raise HTTPException(status_code=404, detail="故障记录不存在或无权限查看")
