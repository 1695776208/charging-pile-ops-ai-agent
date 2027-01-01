from __future__ import annotations

import json
import time
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ChargingPile, FaultReport, Station, WorkOrder
from app.services.integration_service import integration_service

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_SERVER_NAME = "charging-ops-platform-mcp"
MCP_SERVER_VERSION = "1.0.0"


class OpsPlatformMCPServer:
    """标准 MCP（Model Context Protocol）运营平台工具服务。

    暴露 5 个标准工具给 LangGraph Agent、FastAPI `/mcp` JSON-RPC 2.0 端点以及
    官方 `mcp` SDK（stdio / Streamable HTTP / SSE）客户端调用：
    1. `get_energy_storage_realtime` — 电站实时运行与储能遥测状态
    2. `get_power_market_tariff`     — 电力市场多省市分时电价与实时峰谷策略
    3. `get_weather_advisory`        — 高德/Open-Meteo 实时天气与特巡预警
    4. `get_station_equipment_health`— 站点充电桩在线率、故障与逾期工单健康画像
    5. `plan_station_route`          — 高德/OSRM 真实驾车路线规划与一键导航
    """

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "get_energy_storage_realtime",
                "description": "获取储能/光储充站点实时运行数据（充放电功率、负荷率、SOC、SOH、温度、电压、电流、告警）",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "station_id": {
                            "type": "string",
                            "description": "目标充电站点 ID（可选，不传默认返回主示范站点）",
                        }
                    },
                },
            },
            {
                "name": "get_power_market_tariff",
                "description": "查询多省市电力市场分时电价、当前北京时间所处尖峰/峰/平/谷时段及储能套利策略",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "region": {
                            "type": "string",
                            "default": "上海市",
                            "description": "城市或省份名称，例如：上海市、深圳市、广东省、浙江省",
                        }
                    },
                },
            },
            {
                "name": "get_weather_advisory",
                "description": "调用高德/Open-Meteo 实时气象接口查询目标区域天气，并按高温/寒潮/暴雨阈值输出特巡预警",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "region": {"type": "string", "default": "上海市", "description": "目标城市或片区名称"},
                        "lat": {"type": "number", "description": "可选纬度（WGS84/GCJ02）"},
                        "lng": {"type": "number", "description": "可选经度"},
                        "high_temp_c": {"type": "number", "default": 35.0, "description": "高温特巡触发阈值(℃)"},
                        "low_temp_c": {"type": "number", "default": 5.0, "description": "寒潮特巡触发阈值(℃)"},
                    },
                },
            },
            {
                "name": "get_station_equipment_health",
                "description": "查询数据库统计指定站点下所有充电桩在线状态、故障数、在线率及逾期消缺工单",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "station_id": {"type": "string", "description": "站点 ID（留空则汇总全平台）"},
                    },
                },
            },
            {
                "name": "plan_station_route",
                "description": "调用高德驾车路径规划/OSRM 路网计算运维人员到目标站点的真实公路里程、实时预计耗时、红绿灯数与导航链接",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "station_id": {"type": "string", "description": "目标充电站点 ID"},
                        "origin_lat": {"type": "number", "default": 31.2304, "description": "出发点纬度"},
                        "origin_lng": {"type": "number", "default": 121.4737, "description": "出发点经度"},
                    },
                    "required": ["station_id"],
                },
            },
        ]

    async def call_tool(self, db: AsyncSession, tool_name: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        args = arguments or {}
        t0 = time.perf_counter()

        if tool_name == "get_energy_storage_realtime":
            st = None
            if args.get("station_id"):
                st = (await db.execute(select(Station).where(Station.id == args["station_id"]))).scalar_one_or_none()
            if st is None:
                st = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
            code = st.station_code if st else "ST-SH-001"
            name = st.station_name if st else "张江科学城光储超充站"
            piles = []
            if st:
                piles = (await db.execute(select(ChargingPile).where(ChargingPile.station_id == st.id))).scalars().all()
            online = sum(1 for p in piles if p.status == "online")
            faults = sum(1 for p in piles if p.status == "fault")
            res = await integration_service.get_energy_storage_realtime_async(
                code,
                name,
                pile_count=len(piles) or (st.pile_count if st else 4),
                online_piles=online or (st.pile_count if st else 4),
                fault_piles=faults,
            )
            res["mcp_latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return res

        if tool_name == "get_power_market_tariff":
            res = integration_service.get_power_market_tariff(str(args.get("region") or "上海市"))
            res["mcp_latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return res

        if tool_name == "get_weather_advisory":
            from app.models.entities import SysParam

            region = str(args.get("region") or "上海市")
            lat = float(args["lat"]) if args.get("lat") is not None else None
            lng = float(args["lng"]) if args.get("lng") is not None else None

            insp_row = (await db.execute(select(SysParam).where(SysParam.param_key == "inspection_rules"))).scalar_one_or_none()
            insp_rules = (insp_row.param_value or {}) if insp_row else {}
            default_high = float(insp_rules.get("high_temp_alert_c", 35.0))
            default_low = float(insp_rules.get("low_temp_alert_c", 5.0))

            high_temp_c = float(args["high_temp_c"]) if args.get("high_temp_c") is not None else default_high
            low_temp_c = float(args["low_temp_c"]) if args.get("low_temp_c") is not None else default_low
            res = await integration_service.get_weather_advisory_async(
                region, lat, lng, high_temp_c=high_temp_c, low_temp_c=low_temp_c
            )
            res["configured_high_temp_c"] = high_temp_c
            res["configured_low_temp_c"] = low_temp_c
            res["mcp_latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return res

        if tool_name == "get_station_equipment_health":
            st_id = args.get("station_id")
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
                "station_id": st_id or "all",
                "total_piles": len(piles),
                "online_piles": online,
                "fault_piles": sum(1 for p in piles if p.status == "fault"),
                "online_rate_pct": round(online / max(1, len(piles)) * 100, 1),
                "open_faults": sum(1 for f in faults if f.status in ("待核查", "核查通过")),
                "overdue_work_orders": sum(1 for o in orders if o.time_status == "逾期" and o.status not in ("已完成", "已取消")),
                "data_source": "database_live",
                "mcp_latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        if tool_name == "plan_station_route":
            st = None
            if args.get("station_id"):
                st = (await db.execute(select(Station).where(Station.id == args["station_id"]))).scalar_one_or_none()
            if not st:
                return {"error": "station_not_found"}
            # 若未传出发点且目标在深圳片区，默认以深圳南山中心作为参考起点避免跨省路线
            default_lat = 22.5431 if "深圳" in (st.address or "") else 31.2304
            default_lng = 114.0579 if "深圳" in (st.address or "") else 121.4737
            origin_lat = float(args["origin_lat"]) if args.get("origin_lat") is not None else default_lat
            origin_lng = float(args["origin_lng"]) if args.get("origin_lng") is not None else default_lng
            res = await integration_service.plan_station_route_async(
                origin_lat,
                origin_lng,
                {
                    "id": st.id,
                    "station_name": st.station_name,
                    "address": st.address,
                    "latitude": st.latitude,
                    "longitude": st.longitude,
                    "gun_count": st.gun_count,
                },
            )
            res["mcp_latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return res

        return {"error": f"Unknown MCP tool: {tool_name}"}

    # ------------------------------------------------------------------
    # 标准 MCP JSON-RPC 2.0 协议分发（供 FastAPI POST /mcp 端点直接服务）
    # ------------------------------------------------------------------
    async def handle_jsonrpc(self, db: AsyncSession, body: dict[str, Any]) -> dict[str, Any]:
        rpc_id = body.get("id")
        method = body.get("method", "")
        params = body.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
                    "instructions": "充电桩运维管理 AI Agent 标准 MCP 工具服务，提供电站状态、分时电价、实时天气预警、设备健康与高德路线规划 5 大工具。",
                },
            }

        if method in ("notifications/initialized", "initialized"):
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}

        if method == "ping":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"tools": self.list_tools()},
            }

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            known = {t["name"] for t in self.list_tools()}
            if tool_name not in known:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                }
            result = await self.call_tool(db, tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}
                    ],
                    "structuredContent": result,
                    "isError": "error" in result,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


ops_mcp_server = OpsPlatformMCPServer()


def create_standard_mcp_server():
    """构建基于官方 `mcp` Python SDK（MCPServer）的标准 MCP 服务实例。

    支持 stdio（Cursor / Claude Desktop / LangChain MCP Client）与 Streamable HTTP / SSE 传输。
    """
    from mcp.server import MCPServer

    from app.core import database

    server = MCPServer(
        name=MCP_SERVER_NAME,
        title="充电桩运维管理 AI 平台 MCP 工具服务",
        version=MCP_SERVER_VERSION,
        instructions="提供电站实时遥测、电力市场分时电价、高德/Open-Meteo实时天气预警、设备健康画像、高德/OSRM路线规划 5 个标准 MCP 工具。",
    )

    @server.tool()
    async def get_energy_storage_realtime(station_id: str = "") -> str:
        """获取储能/光储充站点实时运行数据（充放电功率、负荷率、SOC、SOH、温度、电压、电流、告警）。"""
        async with database.AsyncSessionLocal() as db:
            res = await ops_mcp_server.call_tool(db, "get_energy_storage_realtime", {"station_id": station_id or None})
        return json.dumps(res, ensure_ascii=False)

    @server.tool()
    async def get_power_market_tariff(region: str = "上海市") -> str:
        """查询多省市电力市场分时电价、当前北京时间所处尖峰/峰/平/谷时段及储能套利策略。"""
        async with database.AsyncSessionLocal() as db:
            res = await ops_mcp_server.call_tool(db, "get_power_market_tariff", {"region": region})
        return json.dumps(res, ensure_ascii=False)

    @server.tool()
    async def get_weather_advisory(
        region: str = "上海市",
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        high_temp_c: float = 35.0,
        low_temp_c: float = 5.0,
    ) -> str:
        """调用高德/Open-Meteo 实时气象接口查询目标区域天气，并按高温/寒潮/暴雨阈值输出特巡预警。"""
        async with database.AsyncSessionLocal() as db:
            res = await ops_mcp_server.call_tool(
                db,
                "get_weather_advisory",
                {
                    "region": region,
                    "lat": lat,
                    "lng": lng,
                    "high_temp_c": high_temp_c,
                    "low_temp_c": low_temp_c,
                },
            )
        return json.dumps(res, ensure_ascii=False)

    @server.tool()
    async def get_station_equipment_health(station_id: str = "") -> str:
        """查询指定站点下所有充电桩在线状态、故障统计、在线率及待办逾期消缺工单。"""
        async with database.AsyncSessionLocal() as db:
            res = await ops_mcp_server.call_tool(db, "get_station_equipment_health", {"station_id": station_id or None})
        return json.dumps(res, ensure_ascii=False)

    @server.tool()
    async def plan_station_route(
        station_id: str,
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
    ) -> str:
        """调用高德驾车路径规划/OSRM 路网计算运维人员到目标站点的真实公里数、预计耗时、红绿灯数与导航链接。"""
        async with database.AsyncSessionLocal() as db:
            res = await ops_mcp_server.call_tool(
                db,
                "plan_station_route",
                {"station_id": station_id, "origin_lat": origin_lat, "origin_lng": origin_lng},
            )
        return json.dumps(res, ensure_ascii=False)

    return server
