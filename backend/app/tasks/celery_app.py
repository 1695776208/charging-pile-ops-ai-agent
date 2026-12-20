"""Celery asynchronous task worker & Beat schedules (Section 2.2, 3.4, 3.12, 9.1)."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import get_settings

settings = get_settings()

try:
    from celery import Celery
    from celery.schedules import crontab

    celery_app = Celery(
        "charging_ops_ai_agent",
        broker=settings.CELERY_BROKER_URL or "amqp://guest:guest@localhost:5672//",
        backend=settings.CELERY_RESULT_BACKEND or "redis://localhost:6379/1",
    )
    celery_app.conf.update(
        timezone="Asia/Shanghai",
        enable_utc=False,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        # 严格对齐方案 3.12 数据更新策略 & 3.4 定时检测
        beat_schedule={
            "scan-due-and-overdue-work-orders": {
                "task": "app.tasks.celery_app.task_scan_overdue_work_orders",
                "schedule": crontab(minute="*/15"),
            },
            "generate-daily-ops-report": {
                "task": "app.tasks.celery_app.task_generate_scheduled_report",
                "schedule": crontab(hour=2, minute=0),  # T+1 凌晨 2 点
                "args": ("daily",),
            },
            "generate-weekly-ops-report": {
                "task": "app.tasks.celery_app.task_generate_scheduled_report",
                "schedule": crontab(day_of_week=1, hour=3, minute=0),  # 每周一凌晨 3 点
                "args": ("weekly",),
            },
            "generate-monthly-ops-report": {
                "task": "app.tasks.celery_app.task_generate_scheduled_report",
                "schedule": crontab(day_of_month=1, hour=4, minute=0),  # 每月1日凌晨 4 点
                "args": ("monthly",),
            },
        },
    )

    @celery_app.task(name="app.tasks.celery_app.task_scan_overdue_work_orders")
    def task_scan_overdue_work_orders() -> dict[str, Any]:
        from app.core.database import AsyncSessionLocal
        from app.services.work_order_service import scan_due_and_overdue_orders

        async def _run():
            async with AsyncSessionLocal() as db:
                return await scan_due_and_overdue_orders(db)

        return asyncio.run(_run())

    @celery_app.task(name="app.tasks.celery_app.task_generate_scheduled_report")
    def task_generate_scheduled_report(report_type: str = "daily") -> dict[str, Any]:
        from app.agents.multi_agents import report_orchestrator_agent
        from app.core.database import AsyncSessionLocal

        async def _run():
            async with AsyncSessionLocal() as db:
                return await report_orchestrator_agent.generate_and_save_report(
                    db, report_type=report_type, push_channels=["in_app", "feishu", "email"]
                )

        return asyncio.run(_run())

except ImportError:
    celery_app = None
