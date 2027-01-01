from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1 import admin, ai_agent, auth, exams, faults, integrations, leaves, messages_stats, work_orders
from app.core import database
from app.core.cache import cache_manager
from app.core.config import get_settings
from app.core.database import init_db
from app.core.observability import configure_tracing, metrics_registry
from app.core.seed import seed_initial_data


def _ensure_demo_assets() -> None:
    """Create rich, vivid SVG charging-pile / field-photo illustrations for demo links."""
    settings = get_settings()
    demo_dir = Path(settings.LOCAL_STORAGE_DIR) / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    svgs = {
        "inspection_ok.svg": ("巡检现场实拍 · 设备正常", "#16a34a", "#dcfce7", "张江光储超充站 1#桩", "枪头温度 34℃ · 滤网清洁 · 灭火器绿区", "OK"),
        "fault_sample.svg": ("故障现场抓拍 · 过温告警", "#dc2626", "#fee2e2", "功率模块 82℃ 过温降额", "进风口滤网积灰 · 风机异常 · 需现场消缺", "82℃"),
        "verify_sample.svg": ("故障核查复测留证", "#2563eb", "#dbeafe", "现场复测属实 · 已转消缺", "平台核查通过 · 已进入 AI 一键派单池", "核查"),
        "pile_super.svg": ("480kW 液冷超充终端", "#0284c7", "#e0f2fe", "华为 FusionCharge 液冷双枪", "运行状态：正常在线 · 液冷压力正常", "480kW"),
        "pile_dc.svg": ("120kW 直流双枪快充桩", "#16a34a", "#dcfce7", "特来电 TLD-DC120K 快充桩", "运行状态：正常在线 · 绝缘阻值正常", "120kW"),
        "pile_fault.svg": ("告警充电桩 · 待消缺", "#dc2626", "#fee2e2", "设备告警停机保护中", "请携带备件到场排查并拍照归档", "告警"),
    }
    for fname, (title, color, soft, subtitle, desc, badge) in svgs.items():
        fp = demo_dir / fname
        fp.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" width="640" height="380">'
            f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0%" stop-color="#0f172a"/><stop offset="100%" stop-color="#1e293b"/>'
            f'</linearGradient></defs>'
            f'<rect width="640" height="380" rx="18" fill="url(#bg)"/>'
            f'<rect x="0" y="0" width="640" height="66" rx="16" fill="{color}"/>'
            f'<text x="28" y="42" fill="#ffffff" font-size="24" font-family="Microsoft YaHei,sans-serif" font-weight="bold">{title}</text>'
            # Charging pile vector illustration on left
            f'<rect x="36" y="96" width="136" height="226" rx="16" fill="#334155" stroke="{color}" stroke-width="4"/>'
            f'<rect x="54" y="116" width="100" height="62" rx="8" fill="#0f172a"/>'
            f'<text x="104" y="156" text-anchor="middle" fill="{soft}" font-size="26" font-family="Microsoft YaHei,sans-serif" font-weight="bold">{badge}</text>'
            f'<rect x="64" y="196" width="80" height="10" rx="5" fill="{color}"/>'
            f'<circle cx="80" cy="242" r="14" fill="#1e293b" stroke="#94a3b8" stroke-width="3"/>'
            f'<circle cx="128" cy="242" r="14" fill="#1e293b" stroke="#94a3b8" stroke-width="3"/>'
            f'<path d="M172 150 C205 150 205 245 178 260" fill="none" stroke="#38bdf8" stroke-width="6" stroke-linecap="round"/>'
            # Right detail panel
            f'<rect x="214" y="96" width="392" height="226" rx="14" fill="rgba(255,255,255,0.06)" stroke="rgba(255,255,255,0.14)" stroke-width="2"/>'
            f'<text x="238" y="148" fill="#ffffff" font-size="24" font-family="Microsoft YaHei,sans-serif" font-weight="bold">{subtitle}</text>'
            f'<text x="238" y="196" fill="#cbd5e1" font-size="18" font-family="Microsoft YaHei,sans-serif">{desc}</text>'
            f'<rect x="238" y="236" width="340" height="58" rx="10" fill="{soft}"/>'
            f'<text x="256" y="272" fill="{color}" font-size="17" font-family="Microsoft YaHei,sans-serif" font-weight="bold">GPS 现场定位已核验 · 运维影像留档</text>'
            f'<text x="36" y="358" fill="#94a3b8" font-size="14" font-family="Microsoft YaHei,sans-serif">充电桩运维管理 AI 平台 · 实时现场凭证</text>'
            f"</svg>",
            encoding="utf-8",
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_tracing()
    _ensure_demo_assets()
    await init_db()
    async with database.AsyncSessionLocal() as db:
        await seed_initial_data(db)
    from app.agents.llm_client import llm_gateway
    from app.agents.intent_router import charging_intent_router

    llm_gateway.warmup()
    charging_intent_router.warmup()
    yield
    await llm_gateway.aclose()


settings = get_settings()
app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="基于 FastAPI + LangGraph + LangChain + RAG + OR-Tools 的充电桩/储能电站运维管理 AI Agent 平台",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def observability_and_rate_limit_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    client_ip = request.client.host if request.client else "127.0.0.1"

    # Sliding-window rate limiting per Section 2.3 (skip health/metrics/static)
    if request.url.path.startswith("/api/"):
        allowed = await cache_manager.check_rate_limit(
            f"ip:{client_ip}",
            limit=settings.RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            metrics_registry.record_http(request.method, request.url.path, 429, time.perf_counter() - t0)
            return JSONResponse(status_code=429, content={"detail": "请求频率过高，触发 API 网关限流保护"})

    response: Response = await call_next(request)
    elapsed = time.perf_counter() - t0
    metrics_registry.record_http(request.method, request.url.path, response.status_code, elapsed)
    response.headers["X-Process-Time-Ms"] = f"{elapsed * 1000:.2f}"
    return response


# Static mounts for uploaded evidence images & generated HTML/PDF ops reports
Path(settings.LOCAL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
Path(settings.REPORT_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.LOCAL_STORAGE_DIR), name="uploads")
app.mount("/reports", StaticFiles(directory=settings.REPORT_STORAGE_DIR), name="reports")

# Register all v1 API routers
app.include_router(auth.router, prefix="/api/v1")
app.include_router(work_orders.router, prefix="/api/v1")
app.include_router(faults.router, prefix="/api/v1")
app.include_router(messages_stats.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(integrations.router, prefix="/api/v1")
app.include_router(leaves.router, prefix="/api/v1")
app.include_router(exams.router, prefix="/api/v1")
app.include_router(ai_agent.router, prefix="/api/v1")


@app.get("/health", tags=["系统监控"])
async def health_check():
    from app.agents.llm_client import llm_gateway

    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "env": settings.APP_ENV,
        "llm": llm_gateway.configured_providers(),
        "cache": cache_manager.stats(),
    }


@app.get("/metrics", tags=["系统监控"])
async def prometheus_metrics():
    return PlainTextResponse(metrics_registry.render_prometheus(), media_type="text/plain; version=0.0.4")


@app.get("/mcp", tags=["标准 MCP 协议服务"])
async def mcp_server_discovery():
    """标准 MCP（Model Context Protocol）Streamable HTTP 端点元信息与工具清单。"""
    from app.mcp_server.ops_mcp import MCP_PROTOCOL_VERSION, MCP_SERVER_NAME, MCP_SERVER_VERSION, ops_mcp_server

    return {
        "protocol": "Model Context Protocol (JSON-RPC 2.0)",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "serverInfo": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
        "transports": {
            "streamable_http_jsonrpc": "POST /mcp",
            "stdio": "python -m app.mcp_server.server --transport stdio",
        },
        "tools": ops_mcp_server.list_tools(),
    }


@app.post("/mcp", tags=["标准 MCP 协议服务"])
async def mcp_jsonrpc_endpoint(request: Request):
    """标准 MCP JSON-RPC 2.0 协议入口（支持 initialize / ping / tools/list / tools/call）。"""
    from app.mcp_server.ops_mcp import ops_mcp_server

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
        )

    async with database.AsyncSessionLocal() as db:
        if isinstance(body, list):
            results = [await ops_mcp_server.handle_jsonrpc(db, item) for item in body if isinstance(item, dict)]
            return JSONResponse(content=results)
        result = await ops_mcp_server.handle_jsonrpc(db, body if isinstance(body, dict) else {})
        return JSONResponse(content=result)
