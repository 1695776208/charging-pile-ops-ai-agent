from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ChargingPile, FaultReport, Station, WorkOrder
from app.services.integration_service import integration_service


class OpsPlatformMCPServer:
    """Section 4.6 & 7.1: 提供统一的运营平台 API 服务，通过标准 MCP Tool Schema 给 Agent 调用。"""

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "get_energy_storage_realtime",
                "description": "获取储能/光储充站点实时运行数据（充放电功率、SOC、SOH、温度、电压、电流、告警）",
                "inputSchema": {
                    "type": "object",
                    "properties": {"station_id": {"type": "string"}},
                    "required": ["station_id"],
                },
            },
            {
                "name": "get_power_market_tariff",
                "description": "查询电力市场分时电价、尖峰谷时段及储能套利收益核算",
                "inputSchema": {
                    "type": "object",
                    "properties": {"region": {"type": "string", "default": "上海市"}},
                },
            },
            {
                "name": "get_weather_advisory",
                "description": "查询目标区域实时天气数据与异常天气（寒潮/高温/暴雨）运维预警",
                "inputSchema": {
                    "type": "object",
                    "properties": {"region": {"type": "string", "default": "上海市"}},
                },
            },
            {
                "name": "get_station_equipment_health",
                "description": "查询指定站点下所有充电桩在线状态、额定功率、故障统计及待办消缺工单",
                "inputSchema": {
                    "type": "object",
                    "properties": {"station_id": {"type": "string"}},
                },
            },
            {
                "name": "plan_station_route",
                "description": "调用地图服务计算运维人员到目标站点的路径距离、预计耗时与导航链接",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "station_id": {"type": "string"},
                        "origin_lat": {"type": "number", "default": 31.2304},
                        "origin_lng": {"type": "number", "default": 121.4737},
                    },
                    "required": ["station_id"],
                },
            },
        ]

    async def call_tool(self, db: AsyncSession, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "get_energy_storage_realtime":
            st = None
            if arguments.get("station_id"):
                st = (await db.execute(select(Station).where(Station.id == arguments["station_id"]))).scalar_one_or_none()
            if st is None:
                st = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
            code = st.station_code if st else "ST-SH-001"
            name = st.station_name if st else "张江科学城光储超充站"
            return integration_service.get_energy_storage_realtime(code, name)

        if tool_name == "get_power_market_tariff":
            return integration_service.get_power_market_tariff(arguments.get("region", "上海市"))

        if tool_name == "get_weather_advisory":
            return integration_service.get_weather_advisory(arguments.get("region", "上海市"))

        if tool_name == "get_station_equipment_health":
            st_id = arguments.get("station_id")
            p_stmt = select(ChargingPile)
            f_stmt = select(FaultReport)
            w_stmt = select(WorkOrder)
            if st_id:
                p_stmt = p_stmt.where(ChargingPile.station_id == st_id)
                f_stmt = f_stmt.where(FaultReport.station_id == st_id)
                w_stmt = w_stmt.where(WorkOrder.station_id == st_id)
            piles = (await db.execute(p_stmt)).scalars().all()
            faults = (await db.execute(f_stmt)).scalars().all()
            orders = (await db.execute(w_stmt)).scalars().all()
            online = sum(1 for p in piles if p.status == "online")
            return {
                "total_piles": len(piles),
                "online_piles": online,
                "fault_piles": sum(1 for p in piles if p.status == "fault"),
                "online_rate_pct": round(online / max(1, len(piles)) * 100, 1),
                "open_faults": sum(1 for f in faults if f.status in ("待核查", "核查通过")),
                "overdue_work_orders": sum(1 for o in orders if o.time_status == "逾期" and o.status not in ("已完成", "已取消")),
            }

        if tool_name == "plan_station_route":
            st = (await db.execute(select(Station).where(Station.id == arguments.get("station_id")))).scalar_one_or_none()
            if not st:
                return {"error": "station_not_found"}
            return integration_service.plan_station_route(
                float(arguments.get("origin_lat", 31.2304)),
                float(arguments.get("origin_lng", 121.4737)),
                {
                    "id": st.id,
                    "station_name": st.station_name,
                    "address": st.address,
                    "latitude": st.latitude,
                    "longitude": st.longitude,
                    "gun_count": st.gun_count,
                },
            )

        return {"error": f"Unknown MCP tool: {tool_name}"}


ops_mcp_server = OpsPlatformMCPServer()
