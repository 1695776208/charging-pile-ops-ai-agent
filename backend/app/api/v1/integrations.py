from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_manager
from app.core.database import get_db
from app.core.observability import metrics_registry
from app.core.security import CurrentUserContext, get_current_user
from app.mcp_server.ops_mcp import ops_mcp_server
from app.models.entities import AIExceptionEvent, FaultReport, Project, Station, WorkOrder

router = APIRouter(prefix="/integrations", tags=["外部系统集成、地图导航与监控预警"])


@router.get("/energy/{station_id}")
async def get_station_energy_realtime(
    station_id: str,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    st = (await db.execute(select(Station).where(Station.id == station_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="站点不存在")
    return await ops_mcp_server.call_tool(db, "get_energy_storage_realtime", {"station_id": st.id})


@router.get("/power-market")
async def get_power_market(
    region: str = Query(default="上海市"),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ops_mcp_server.call_tool(db, "get_power_market_tariff", {"region": region})


@router.get("/weather")
async def get_weather(
    region: str = Query(default="上海市"),
    lat: float | None = Query(default=None),
    lng: float | None = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ops_mcp_server.call_tool(db, "get_weather_advisory", {"region": region, "lat": lat, "lng": lng})


@router.get("/navigation/{station_id}")
async def get_station_navigation(
    station_id: str,
    origin_lat: float | None = Query(default=None),
    origin_lng: float | None = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.10 二期扩展：通过标准 MCP 路线规划工具调用高德/OSRM 计算真实驾车路线与导航卡片。"""
    st = (await db.execute(select(Station).where(Station.id == station_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="站点不存在")
    return await ops_mcp_server.call_tool(
        db,
        "plan_station_route",
        {"station_id": st.id, "origin_lat": origin_lat, "origin_lng": origin_lng},
    )


@router.get("/monitor/overview")
async def get_monitoring_overview(
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Section 3.14 & 8.2/8.3: 监控预警与异常处理总览。"""
    overdue_orders = (
        await db.execute(
            select(WorkOrder).where(WorkOrder.time_status == "逾期", WorkOrder.status.notin_(["已完成", "已取消"]))
        )
    ).scalars().all()
    unverified_faults = (
        await db.execute(select(FaultReport).where(FaultReport.status == "待核查"))
    ).scalars().all()
    exceptions = (
        await db.execute(select(AIExceptionEvent).order_by(desc(AIExceptionEvent.created_at)).limit(30))
    ).scalars().all()
    projects = (await db.execute(select(Project))).scalars().all()
    stations = (await db.execute(select(Station))).scalars().all()

    return {
        "metrics": metrics_registry.snapshot(),
        "cache": cache_manager.stats(),
        "alerts": {
            "overdue_work_orders": len(overdue_orders),
            "unverified_faults": len(unverified_faults),
            "open_exceptions": sum(1 for e in exceptions if e.status == "open"),
            "missing_extinguisher_stations": [s.station_name for s in stations if s.extinguisher_status == "无"],
        },
        "exception_events": [
            {
                "id": e.id,
                "task_id": e.task_id,
                "event_type": e.event_type,
                "severity": e.severity,
                "source": e.source,
                "description": e.description,
                "impact_analysis": e.impact_analysis,
                "replan_triggered": e.replan_triggered,
                "status": e.status,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in exceptions
        ],
        "platform_counts": {"projects": len(projects), "stations": len(stations)},
    }
