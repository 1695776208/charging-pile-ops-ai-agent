"""Tests for Production Persistence & Database Scalability upgrades:
  1. LangGraph Persistent Checkpointer (AsyncSqliteSaver) true restart recovery:
     start_workflow() -> interrupt() -> DESTROY & REBUILD brand-new runner instance
     -> confirm_workflow() natively resumes via `persistent_checkpointer`!
  2. WorkOrder Keyset Cursor Pagination API correctness (exact order, zero duplicates,
     has_more termination, malformed cursor 400 validation).
  3. Production composite indexes verification on SQLite metadata.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["DISABLE_LIVE_LLM"] = "1"

from app.agents.workflow import MaintenanceWorkflowRunner  # noqa: E402
from app.core import database  # noqa: E402
from app.core.database import reconfigure_database  # noqa: E402
from app.main import app  # noqa: E402


def _login(client: TestClient, username: str = "admin", password: str = "Admin@123") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_composite_indexes_and_cursor_pagination(tmp_path):
    db_file = tmp_path / "cursor_test.db"
    reconfigure_database(f"sqlite+aiosqlite:///{db_file.as_posix()}")

    with TestClient(app) as client:
        hdr = _login(client, "admin")

        # 1. Verify all composite indexes were created
        async def _list_indexes() -> set[str]:
            names: set[str] = set()
            async with database.engine.connect() as conn:
                for tbl in ("work_order", "work_order_subtask", "fault_report", "message"):
                    rows = (await conn.execute(text(f"PRAGMA index_list({tbl})"))).fetchall()
                    for r in rows:
                        names.add(str(r[1]))
            return names

        idx_names = asyncio.run(_list_indexes())
        for expected in (
            "ix_wo_proj_status_created_id",
            "ix_wo_inspector_status_created",
            "ix_wo_station_created",
            "ix_subtask_assignee_plan_status",
            "ix_subtask_wo_status",
            "ix_fault_proj_status_created",
            "ix_fault_station_level_created",
            "ix_msg_user_read_created",
        ):
            assert expected in idx_names, f"Missing composite index: {expected}"

        # 2. Fetch full work-orders list for ground-truth ordering
        full_resp = client.get("/api/v1/work-orders", headers=hdr)
        assert full_resp.status_code == 200
        full_ids = [it["id"] for it in full_resp.json()["items"]]
        assert len(full_ids) >= 5

        # 3. Traverse all pages via Keyset Cursor Pagination (limit=3)
        collected_ids: list[str] = []
        cursor = None
        pages = 0
        while True:
            params = {"limit": 3}
            if cursor:
                params["cursor"] = cursor
            r = client.get("/api/v1/work-orders", headers=hdr, params=params)
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["pagination"]["mode"] == "keyset_cursor"
            page_items = body["items"]
            collected_ids.extend(it["id"] for it in page_items)
            pages += 1
            if not body["pagination"]["has_more"]:
                assert body["pagination"]["next_cursor"] is None
                break
            cursor = body["pagination"]["next_cursor"]
            assert cursor and "|" in cursor
            assert pages <= 50

        assert len(collected_ids) == len(set(collected_ids)), "Cursor pagination produced duplicates!"
        assert collected_ids == full_ids, "Cursor pagination order diverged from full query!"

        # 4. Malformed cursor returns clean 400
        bad = client.get("/api/v1/work-orders", headers=hdr, params={"limit": 3, "cursor": "bad-cursor"})
        assert bad.status_code == 400


def test_langgraph_persistent_checkpointer_survives_full_restart(tmp_path):
    """Prove LangGraph interrupt() state survives complete runner destruction & recreation."""
    db_file = tmp_path / "restart_ckpt_test.db"
    reconfigure_database(f"sqlite+aiosqlite:///{db_file.as_posix()}")

    with TestClient(app) as client:
        hdr = _login(client, "admin")
        # Create an AI scheduling task via DB/API to get a valid task_id
        # First fetch a project_id
        proj_resp = client.get("/api/v1/work-orders", headers=hdr)
        project_id = proj_resp.json()["items"][0]["project_id"]

        async def _run_restart_simulation() -> dict:
            from app.models.entities import AIAgentTask

            task = AIAgentTask(
                task_type="schedule",
                project_id=project_id,
                input_payload={
                    "order_type": "巡视",
                    "inspect_frequency": "半月",
                    "inspect_cycle_count": 1,
                    "inspect_count": 1,
                    "project_id": project_id,
                },
            )
            async with database.AsyncSessionLocal() as db:
                db.add(task)
                await db.commit()
                await db.refresh(task)
                task_id = task.id

            # Process 1: Start workflow -> hits human_confirmation interrupt() and persists to disk
            runner_before_restart = MaintenanceWorkflowRunner()
            await runner_before_restart.start_workflow(task_id)
            status_before = runner_before_restart.checkpointer_status()
            assert status_before["persistent"] is True
            assert status_before["backend"] == "sqlite"
            await runner_before_restart.close()
            del runner_before_restart

            # Process 2 (brand-new instance, zero RAM state!): Resume natively from persisted SQLite checkpoint
            runner_after_restart = MaintenanceWorkflowRunner()
            assert runner_after_restart._active_thread == {}
            res = await runner_after_restart.confirm_workflow(
                task_id,
                {"approved": True, "plan_key": "plan_a", "comment": "重启后原生断点恢复验收"},
            )
            await runner_after_restart.close()
            return res

        result = asyncio.run(_run_restart_simulation())
        dispatch = result.get("dispatch_result") or {}
        assert dispatch.get("resumed_via") == "persistent_checkpointer", f"Did not resume natively: {dispatch}"
        assert dispatch.get("checkpointer_backend") == "sqlite"
        assert dispatch.get("work_order_id"), f"Expected created work_order_id: {dispatch}"
        assert dispatch.get("approved_plan_id") == "A"
