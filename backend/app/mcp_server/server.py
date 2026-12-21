from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# 确保直接运行或 -m 运行时均可找到 app 包
BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database  # noqa: E402
from app.core.database import init_db  # noqa: E402
from app.core.seed import seed_initial_data  # noqa: E402
from app.mcp_server.ops_mcp import create_standard_mcp_server  # noqa: E402


async def _bootstrap_db() -> None:
    await init_db()
    async with database.AsyncSessionLocal() as db:
        await seed_initial_data(db)


def main() -> None:
    parser = argparse.ArgumentParser(description="充电桩运维管理 AI 平台标准 MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default="stdio",
        help="MCP 传输方式：stdio（默认，适合 Cursor/Claude Desktop）、streamable-http 或 sse",
    )
    args = parser.parse_args()

    asyncio.run(_bootstrap_db())
    server = create_standard_mcp_server()
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
