from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["DISABLE_LIVE_LLM"] = "1"

from app.core.database import reconfigure_database  # noqa: E402
from app.main import app  # noqa: E402
from app.services.work_order_service import calculate_subtask_count  # noqa: E402


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("db") / "test_charging_ops.db"
    reconfigure_database(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str = "Admin@123") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_subtask_formulas_exact():
    # 巡视/设备检查/其他 = 站点数量 × 巡检周期 × 巡检频率
    r1 = calculate_subtask_count("巡视", 3, 2, "日", 2)
    assert r1["subtask_count"] == 12
    r2 = calculate_subtask_count("设备检查", 2, 3, "周", 1)
    assert r2["subtask_count"] == 6
    # 特巡 = 站点数量 × 巡检次数
    r3 = calculate_subtask_count("特巡", 3, 5, "日", 4)
    assert r3["subtask_count"] == 12
    # 消缺 = 1
    r4 = calculate_subtask_count("消缺", 5, 10, "日", 3)
    assert r4["subtask_count"] == 1


def test_health_metrics_and_auth_scopes(client: TestClient):
    assert client.get("/health").status_code == 200
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "charging_ops_http_requests_total" in metrics.text

    # WeChat demo login & new user pending approval
    wx_ok = client.post("/api/v1/auth/wechat-login", json={"code": "demo_staff"})
    assert wx_ok.status_code == 200
    assert wx_ok.json()["status"] == "approved"

    wx_new = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "new_user_999", "phone": "13899990001", "nickname": "新入职运维员"},
    )
    assert wx_new.status_code == 200
    assert wx_new.json()["status"] == "pending_approval"

    # Data scope isolation: platform >= project >= station >= personal
    h_admin = _login(client, "admin")
    h_proj = _login(client, "proj_mgr")
    h_station = _login(client, "station_mgr")
    h_staff = _login(client, "staff02")

    n_admin = client.get("/api/v1/work-orders", headers=h_admin).json()["summary"]["total"]
    n_proj = client.get("/api/v1/work-orders", headers=h_proj).json()["summary"]["total"]
    n_station = client.get("/api/v1/work-orders", headers=h_station).json()["summary"]["total"]
    n_staff = client.get("/api/v1/work-orders", headers=h_staff).json()["summary"]["total"]
    assert n_admin >= n_proj >= n_station >= 1
    assert n_admin > n_staff >= 1


def test_work_order_inspection_fault_asset_and_stats_flow(client: TestClient):
    h_admin = _login(client, "admin")
    cascade = client.get("/api/v1/faults/cascade", headers=h_admin).json()
    project_id = cascade["projects"][0]["id"]
    station_id = cascade["stations"][0]["id"]
    pile_id = cascade["piles"][0]["id"]

    # 1. Create 特巡 work order -> 2 stations * 2 count = 4 subtasks
    staff_opts = client.get("/api/v1/admin/staff-options", headers=h_admin).json()["items"]
    assert len(staff_opts) >= 10  # 12 field engineers seeded, platform/project desk admins excluded
    assert all(u["username"] != "admin" for u in staff_opts)
    first_eng_id = staff_opts[0]["id"]

    station_ids = [s["id"] for s in cascade["stations"][:2]]
    today = date.today()
    wo_resp = client.post(
        "/api/v1/work-orders",
        headers=h_admin,
        json={
            "order_name": "端到端寒潮特巡工单",
            "order_type": "特巡",
            "project_id": project_id,
            "station_id": station_id,
            "station_ids": station_ids,
            "inspector_id": first_eng_id,
            "inspect_start_date": str(today),
            "inspect_end_date": str(today + timedelta(days=2)),
            "inspect_frequency": "日",
            "inspect_cycle_count": 1,
            "inspect_count": 2,
            "remark": "自动化集成测试",
        },
    )
    assert wo_resp.status_code == 200, wo_resp.text
    wo_data = wo_resp.json()
    assert wo_data["generated_subtasks"] == 4
    wo_id = wo_data["id"]

    # Accept -> start subtask -> submit inspection -> export Excel
    assert client.post(f"/api/v1/work-orders/{wo_id}/accept", headers=h_admin).status_code == 200
    subs = client.get(f"/api/v1/work-orders/{wo_id}/subtasks", headers=h_admin).json()["items"]
    assert len(subs) == 4
    first_sub_id = subs[0]["id"]
    start_res = client.post(
        f"/api/v1/subtasks/{first_sub_id}/start?lat=31.2047&lng=121.5912", headers=h_admin
    )
    assert start_res.status_code == 200
    assert start_res.json()["status"] == "巡检中"

    insp_res = client.post(
        "/api/v1/inspections",
        headers=h_admin,
        json={
            "subtask_id": first_sub_id,
            "checkin_location": "张江站点GPS签到",
            "items": [
                {"category": "外观与枪头", "item_name": "枪头温感", "check_result": "正常", "remark": "良好"},
                {"category": "消防与监控", "item_name": "灭火器气压", "check_result": "异常", "remark": "需复查"},
            ],
            "remark": "发现1处压力表偏低，已拍照留档。",
            "images": ["/uploads/demo/inspection_ok.svg"],
            "complete_subtask": True,
        },
    )
    assert insp_res.status_code == 200, insp_res.text
    assert insp_res.json()["abnormal_count"] == 1

    # Export Excel
    exp = client.get(f"/api/v1/work-orders/{wo_id}/export", headers=h_admin)
    assert exp.status_code == 200
    assert exp.content[:2] == b"PK"

    # Reject -> Redispatch -> Cancel flow
    wo2 = client.post(
        "/api/v1/work-orders",
        headers=h_admin,
        json={
            "order_name": "退回重派测试消缺单",
            "order_type": "消缺",
            "project_id": project_id,
            "station_id": station_id,
            "inspector_id": first_eng_id,
            "inspect_start_date": str(today),
            "inspect_end_date": str(today + timedelta(days=1)),
        },
    ).json()
    assert wo2["generated_subtasks"] == 1
    assert client.post(f"/api/v1/work-orders/{wo2['id']}/reject", headers=h_admin, json={"reason": "人员冲突"}).json()["status"] == "已退回"
    assert client.post(f"/api/v1/work-orders/{wo2['id']}/redispatch", headers=h_admin, json={}).json()["status"] == "待接单"
    assert client.post(f"/api/v1/work-orders/{wo2['id']}/cancel", headers=h_admin, json={"reason": "取消测试"}).json()["status"] == "已取消"

    # 2. Fault draft -> confirm report -> verify with auto work order
    draft = client.post(
        "/api/v1/faults/report",
        headers=h_admin,
        json={
            "project_id": project_id,
            "station_id": station_id,
            "pile_id": pile_id,
            "fault_level": "危急",
            "fault_category": "功率模块过温",
            "description": "满载测试模块报85℃过温保护",
            "images": ["/uploads/demo/fault_sample.svg"],
            "save_as_draft": True,
        },
    ).json()
    assert draft["status"] == "待上报"
    reported = client.post(
        "/api/v1/faults/report",
        headers=h_admin,
        json={
            "id": draft["id"],
            "project_id": project_id,
            "station_id": station_id,
            "pile_id": pile_id,
            "fault_level": "危急",
            "fault_category": "功率模块过温",
            "description": "满载测试模块报85℃过温保护，确认上报",
            "images": ["/uploads/demo/fault_sample.svg"],
            "save_as_draft": False,
        },
    ).json()
    assert reported["status"] == "待核查"
    verified = client.post(
        "/api/v1/faults/verify",
        headers=h_admin,
        json={
            "fault_id": reported["id"],
            "verify_status": "核查通过",
            "verify_level": "危急",
            "verify_desc": "现场复测属实，触发消缺闭环",
            "auto_create_work_order": True,
        },
    ).json()
    assert verified["status"] == "核查通过"
    assert verified["created_work_order_no"] is not None

    # 3. Phase 2 Asset Ledger update (gun_count, extinguisher dynamic form, cameras & password) + Excel export
    upd_st = client.put(
        f"/api/v1/admin/assets/stations/{station_id}",
        headers=h_admin,
        json={
            "gun_count": 12,
            "extinguisher_status": "有",
            "extinguisher_items": [{"code": "EXT-NEW-01", "spec": "MFZ/ABC5 5kg干粉", "manufacture_date": "2026-01-10"}],
            "camera_dome_count": 3,
            "camera_bullet_count": 5,
            "camera_password": "NewCam@2026",
        },
    )
    assert upd_st.status_code == 200
    assert upd_st.json()["gun_count"] == 12
    assert client.get("/api/v1/admin/assets/export", headers=h_admin).content[:2] == b"PK"

    # 4. Statistics, Messages, Navigation, Rule Hot Reload
    stats = client.get("/api/v1/statistics", headers=h_admin)
    assert stats.status_code == 200
    assert len(stats.json()["order_type_distribution"]) == 5
    assert client.get("/api/v1/admin/reports/export", headers=h_admin).content[:2] == b"PK"
    assert client.get(f"/api/v1/integrations/navigation/{station_id}", headers=h_admin).status_code == 200
    assert client.get("/api/v1/messages", headers=h_admin).status_code == 200

    rule_upd = client.put(
        "/api/v1/admin/system/params/work_order_rules",
        headers=h_admin,
        json={"param_value": {"max_daily_subtasks_per_staff": 7, "max_replan_count": 3}, "bump_version": True},
    )
    assert rule_upd.status_code == 200
    assert rule_upd.json()["rule_version"] == "v1.0.1"


def test_langgraph_agent_interrupt_confirm_replan_and_rag(client: TestClient):
    h_admin = _login(client, "admin")

    # 1. Create LangGraph task -> Start -> Interrupt at human_confirmation
    t_resp = client.post(
        "/api/v1/ai/agent/tasks",
        headers=h_admin,
        json={"order_type": "巡视", "inspect_frequency": "日", "inspect_cycle_count": 2, "inspect_count": 1},
    )
    assert t_resp.status_code == 200
    task_id = t_resp.json()["task_id"]

    start_resp = client.post(f"/api/v1/ai/agent/tasks/{task_id}/start?sync=true", headers=h_admin)
    assert start_resp.status_code == 200, start_resp.text
    task_state = start_resp.json()
    assert task_state["status"] == "waiting_confirmation"
    assert len(task_state["scored_plans"]) == 3
    assert len(task_state["traces"]) >= 9

    # 2. Confirm Plan A -> Resume LangGraph -> Idempotent Dispatch -> Completed
    confirm_resp = client.post(
        f"/api/v1/ai/agent/tasks/{task_id}/confirm",
        headers=h_admin,
        json={"approved": True, "plan_id": "A", "adjustments": []},
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    resumed_task = confirm_resp.json()["task"]
    assert resumed_task["status"] == "completed"
    assert resumed_task["dispatch_result"]["work_order_no"] is not None

    # 3. Trigger Exception Replan -> Interrupt again -> Confirm Plan B
    replan_resp = client.post(
        f"/api/v1/ai/agent/tasks/{task_id}/replan",
        headers=h_admin,
        json={"event_type": "人员缺勤", "severity": "high", "description": "李明突发请假触发局部重排"},
    )
    assert replan_resp.status_code == 200, replan_resp.text
    rp_task = replan_resp.json()["task"]
    assert rp_task["replan_count"] == 1
    assert rp_task["status"] == "waiting_confirmation"

    confirm_rp = client.post(
        f"/api/v1/ai/agent/tasks/{task_id}/confirm",
        headers=h_admin,
        json={"approved": True, "plan_id": "B"},
    )
    assert confirm_rp.status_code == 200
    assert confirm_rp.json()["task"]["status"] == "completed"

    # 4. Individual AI Agents + Operational Report + Compare + Assistant Ask + Risk + RAG + MCP
    assert client.post("/api/v1/ai/work-order/generate", headers=h_admin, json={"order_type": "特巡", "inspect_count": 2}).status_code == 200
    diag = client.post("/api/v1/ai/fault/diagnose", headers=h_admin, json={"description": "2#直流快充桩功率模块82℃过温告警"}).json()
    assert len(diag["root_causes"]) >= 2 and len(diag["rag_references"]) >= 1
    assert client.post("/api/v1/ai/inspection/report", headers=h_admin, json={"raw_notes": "现场一切正常"}).status_code == 200
    assert client.post("/api/v1/ai/maintenance/suggest", headers=h_admin, json={"diagnosis_summary": "模块过温"}).status_code == 200
    assert client.post("/api/v1/ai/risk/check", headers=h_admin, json={"scope": "all"}).json()["finding_count"] >= 1

    rep1 = client.post("/api/v1/ai/report/generate", headers=h_admin, json={"report_type": "daily", "push_channels": ["in_app", "feishu"]}).json()
    rep2 = client.post("/api/v1/ai/report/generate", headers=h_admin, json={"report_type": "instant", "push_channels": ["in_app"]}).json()
    cmp_res = client.get(f"/api/v1/ai/reports/compare?report_a_id={rep1['id']}&report_b_id={rep2['id']}", headers=h_admin)
    assert cmp_res.status_code == 200
    assert "deltas" in cmp_res.json()

    ask = client.post("/api/v1/ai/assistant/ask", headers=h_admin, json={"question": "直流快充桩过温怎么办？", "report_id": rep1["id"]})
    assert ask.status_code == 200 and len(ask.json()["answer"]) > 10

    # RAG multi-format upload (txt) + search
    up = client.post(
        "/api/v1/ai/knowledge/upload",
        headers=h_admin,
        data={"title": "液冷枪头维护补充说明", "category": "SOP知识库"},
        files={"file": ("liquid_gun.txt", "液冷充电枪头每季度必须检查冷却液压力和O型密封圈防渗漏。".encode("utf-8"), "text/plain")},
    )
    assert up.status_code == 200
    search = client.get("/api/v1/ai/knowledge/search?query=冷却液压力", headers=h_admin).json()
    assert len(search["hits"]) >= 1

    # MCP tool catalog & invoke (REST + standard JSON-RPC 2.0 POST /mcp)
    mcp_tools = client.get("/api/v1/ai/mcp/tools", headers=h_admin).json()["tools"]
    assert len(mcp_tools) == 5
    mcp_call = client.post("/api/v1/ai/mcp/call?tool_name=get_power_market_tariff", headers=h_admin, json={"region": "上海市"})
    assert mcp_call.status_code == 200
    assert "periods" in mcp_call.json()["result"]
    assert "current_tier" in mcp_call.json()["result"]

    # Standard MCP JSON-RPC 2.0 protocol checks: initialize -> tools/list -> tools/call
    rpc_init = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "pytest", "version": "1.0"}}})
    assert rpc_init.status_code == 200
    assert rpc_init.json()["result"]["serverInfo"]["name"] == "charging-ops-platform-mcp"

    rpc_list = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert rpc_list.status_code == 200
    rpc_tool_names = {t["name"] for t in rpc_list.json()["result"]["tools"]}
    assert rpc_tool_names == {
        "get_energy_storage_realtime",
        "get_power_market_tariff",
        "get_weather_advisory",
        "get_station_equipment_health",
        "plan_station_route",
    }

    rpc_health = client.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_station_equipment_health", "arguments": {}}})
    assert rpc_health.status_code == 200
    assert rpc_health.json()["result"]["structuredContent"]["data_source"] == "database_live"

    rpc_weather = client.post("/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_weather_advisory", "arguments": {"region": "上海市"}}})
    assert rpc_weather.status_code == 200
    assert "temperature_c" in rpc_weather.json()["result"]["structuredContent"]

    stations_resp = client.get("/api/v1/faults/cascade", headers=h_admin).json()["stations"]
    first_st_id = stations_resp[0]["id"]
    rpc_route = client.post("/mcp", json={"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "plan_station_route", "arguments": {"station_id": first_st_id}}})
    assert rpc_route.status_code == 200
    assert "estimated_road_km" in rpc_route.json()["result"]["structuredContent"]
    assert "route_summary" in rpc_route.json()["result"]["structuredContent"]

    # Official mcp SDK MCPServer registration check
    from app.mcp_server.ops_mcp import create_standard_mcp_server

    std_mcp = create_standard_mcp_server()
    assert std_mcp is not None

    # WebSocket live progress channel
    with client.websocket_connect(f"/api/v1/ws/agent/tasks/{task_id}") as ws:
        ev = ws.receive_json()
        assert ev["task_id"] == task_id
        assert "progress" in ev


def test_strict_permissions_one_click_dispatch_leaves_and_panorama(client: TestClient):
    h_admin = _login(client, "admin")
    h_station = _login(client, "station_mgr")
    h_staff = _login(client, "staff01")

    # 1. Only platform admin can manage roles/users/system params
    assert client.get("/api/v1/admin/roles", headers=h_station).status_code == 403
    assert client.get("/api/v1/admin/users", headers=h_station).status_code == 403
    assert client.get("/api/v1/admin/system/params", headers=h_station).status_code == 403
    assert client.get("/api/v1/admin/roles", headers=h_admin).status_code == 200

    # 2. Field staff cannot invoke AI one-click dispatch
    assert client.post("/api/v1/ai/schedule/one-click", headers=h_staff, json={"order_type": "巡视"}).status_code == 403

    # 3. Station manager one-click scheduling stays locked to own station (sane distance <= 100km, never cross-province!)
    sched = client.post("/api/v1/ai/schedule/one-click", headers=h_station, json={"order_type": "巡视"})
    assert sched.status_code == 200, sched.text
    sdata = sched.json()
    assert sdata["status"] == "waiting_confirmation"
    assert len(sdata["scored_plans"]) == 3
    for plan in sdata["scored_plans"]:
        assert plan["estimated_total_km"] <= 100.0
        assert len(plan["assignments"]) >= 1
        assert plan["assignments"][0]["assignee_name"]

    # Confirm & verify real work orders created
    conf = client.post(f"/api/v1/ai/agent/tasks/{sdata['task_id']}/confirm", headers=h_station, json={"approved": True, "plan_id": "A"})
    assert conf.status_code == 200
    assert len(conf.json()["task"]["dispatch_result"]["work_orders"]) >= 1

    # 4. Workbench (with proactive advisories) & Station Panorama & Map Data & Checklist & Admin Add Station/Pile
    wb = client.get("/api/v1/dashboard/workbench", headers=h_admin)
    assert wb.status_code == 200
    wb_json = wb.json()
    assert "kpis" in wb_json and "subtask_bars" in wb_json and len(wb_json.get("advisories", [])) >= 2
    assert any(a["id"] == "adv_special_patrol" for a in wb_json["advisories"])
    assert any(a["id"] == "adv_semi_monthly" for a in wb_json["advisories"])

    # Mobile H5 map-data & 5-type standard inspection checklists + admin template hot-reload
    map_res = client.get("/api/v1/assets/map-data", headers=h_staff)
    assert map_res.status_code == 200
    assert len(map_res.json()["items"]) >= 32 and len(map_res.json()["stations"]) >= 8

    tpls_res = client.get("/api/v1/admin/inspection-templates", headers=h_admin)
    assert tpls_res.status_code == 200 and len(tpls_res.json()["items"]) == 5
    for ot, min_cnt in [("巡视", 6), ("特巡", 5), ("消缺", 5), ("设备检查", 6), ("其他", 3)]:
        cl_res = client.get(f"/api/v1/inspections/checklist?order_type={ot}", headers=h_staff)
        assert cl_res.status_code == 200 and len(cl_res.json()["items"]) >= min_cnt

    # Non-admin forbidden from modifying templates; admin update hot-reloads immediately to H5
    assert client.put("/api/v1/admin/inspection-templates/消缺", headers=h_station, json={"items": [{"category": "测试", "item_name": "越权项"}]}).status_code == 403
    orig_defect = client.get("/api/v1/inspections/checklist?order_type=消缺", headers=h_staff).json()
    upd_items = orig_defect["items"] + [{"category": "附加复核", "item_name": "枪头热成像复拍归档", "check_standard": "红外照片存档", "require_photo": True}]
    upd_tpl = client.put("/api/v1/admin/inspection-templates/消缺", headers=h_admin, json={"template_name": orig_defect["template_name"], "description": orig_defect["description"], "items": upd_items})
    assert upd_tpl.status_code == 200
    assert len(client.get("/api/v1/inspections/checklist?order_type=消缺", headers=h_staff).json()["items"]) == len(upd_items)
    assert client.post("/api/v1/admin/inspection-templates/消缺/reset", headers=h_admin).status_code == 200

    # Unassigned semi-monthly work order -> AI one-click dispatch replaces parent 待派单 cleanly
    proj_sh_id = client.get("/api/v1/admin/projects", headers=h_admin).json()["items"][0]["id"]
    sh_stations = client.get(f"/api/v1/admin/stations?project_id={proj_sh_id}", headers=h_admin).json()["items"]
    unassigned_wo = client.post(
        "/api/v1/work-orders",
        headers=h_admin,
        json={
            "order_name": "测试半月巡检待派单",
            "order_type": "巡视",
            "project_id": proj_sh_id,
            "station_id": sh_stations[0]["id"],
            "station_ids": [s["id"] for s in sh_stations[:3]],
            "save_as_unassigned": True,
            "inspect_start_date": str(date.today()),
            "inspect_end_date": str(date.today() + timedelta(days=3)),
            "inspect_frequency": "半月",
            "inspect_cycle_count": 1,
            "inspect_count": 1,
        },
    )
    assert unassigned_wo.status_code == 200, unassigned_wo.text
    assert unassigned_wo.json()["status"] == "待派单"
    uwo_id = unassigned_wo.json()["id"]
    ai_u = client.post(
        "/api/v1/ai/schedule/one-click",
        headers=h_admin,
        json={
            "project_id": proj_sh_id,
            "station_id": sh_stations[0]["id"],
            "station_ids": [s["id"] for s in sh_stations[:3]],
            "order_type": "巡视",
            "inspect_frequency": "半月",
            "source_work_order_id": uwo_id,
        },
    )
    assert ai_u.status_code == 200
    ai_u_conf = client.post(f"/api/v1/ai/agent/tasks/{ai_u.json()['task_id']}/confirm", headers=h_admin, json={"approved": True, "plan_id": "A"})
    assert ai_u_conf.status_code == 200
    dispatched_list = ai_u_conf.json()["task"]["dispatch_result"]["work_orders"]
    assert len(dispatched_list) >= 3
    assert all(w["inspector_name"] != "平台调度管理员" for w in dispatched_list)
    assert client.get(f"/api/v1/work-orders/{uwo_id}", headers=h_admin).status_code == 404  # parent 待派单 cleanly replaced

    # Admin-only station & pile creation
    assert client.post("/api/v1/admin/stations", headers=h_station, json={"project_id": proj_sh_id, "station_name": "越权站"}).status_code == 403
    new_st = client.post("/api/v1/admin/stations", headers=h_admin, json={"project_id": proj_sh_id, "station_name": "测试新建超充站", "address": "上海市测试路1号"})
    assert new_st.status_code == 200
    new_pile = client.post("/api/v1/admin/piles", headers=h_admin, json={"station_id": new_st.json()["id"], "pile_name": "测试1#超充桩", "rated_power_kw": 480})
    assert new_pile.status_code == 200

    stations = client.get("/api/v1/admin/stations", headers=h_station).json()["items"]
    assert len(stations) == 1  # station manager sees ONLY own station!
    pano = client.get(f"/api/v1/admin/stations/{stations[0]['id']}/panorama", headers=h_station)
    assert pano.status_code == 200
    assert len(pano.json()["piles"]) >= 1 and len(pano.json()["managers"]) >= 1

    # 5. Leave Request -> Approve -> 1-click Reassign unfinished orders (must go to field engineer, NEVER admin!)
    leaves = client.get("/api/v1/leaves", headers=h_admin).json()["items"]
    pending_leave = next((x for x in leaves if x["status"] == "待审批"), None)
    assert pending_leave is not None
    rev = client.post(f"/api/v1/leaves/{pending_leave['id']}/review", headers=h_admin, json={"status": "已批准"})
    assert rev.status_code == 200
    cands = rev.json().get("candidate_replacements", [])
    assert len(cands) >= 1 and all(c["real_name"] != "平台调度管理员" for c in cands)
    reas = client.post(f"/api/v1/leaves/{pending_leave['id']}/reassign", headers=h_admin, json={})
    assert reas.status_code == 200
    assert reas.json()["replacement_name"] and reas.json()["replacement_name"] != "平台调度管理员"

    # 6. After semi-monthly AI dispatch above, adv_semi_monthly advisory should automatically disappear once WO-202612-001 is dispatched!
    all_unassigned = [w for w in client.get("/api/v1/work-orders?status=待派单", headers=h_admin).json()["items"] if w["order_type"] == "巡视"]
    for uwo in all_unassigned:
        ai_p = client.post("/api/v1/ai/schedule/one-click", headers=h_admin, json={"order_type": "巡视", "inspect_frequency": "半月", "station_ids": uwo["station_ids"], "source_work_order_id": uwo["id"]}).json()
        client.post(f"/api/v1/ai/agent/tasks/{ai_p['task_id']}/confirm", headers=h_admin, json={"approved": True, "plan_id": "A"})
    wb_after = client.get("/api/v1/dashboard/workbench", headers=h_admin).json()
    assert not any(a["id"] == "adv_semi_monthly" for a in wb_after["advisories"])


def test_copilot_multi_turn_route_feishu_and_kb_exams(client: TestClient):
    h_admin = _login(client, "admin")
    h_staff = _login(client, "staff01")

    # 1. Multi-turn Copilot for 李明(staff01): performance -> multi-stop route -> Feishu work report -> practice quiz
    r1 = client.post("/api/v1/ai/copilot/chat", headers=h_staff, json={"message": "我这个月业绩和排名怎么样？", "channel": "h5"})
    assert r1.status_code == 200, r1.text
    sid = r1.json()["session_id"]
    assert any(t["tool"] == "query_my_performance" for t in r1.json()["tool_traces"])

    r2 = client.post(
        "/api/v1/ai/copilot/chat",
        headers=h_staff,
        json={"session_id": sid, "message": "帮我规划去张江、虹桥、嘉定的最优路线顺序", "channel": "h5"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["session_id"] == sid
    route_cards = [c for c in r2.json()["action_cards"] if c["type"] == "multi_stop_route"]
    assert len(route_cards) == 1 and len(route_cards[0]["legs"]) == 3

    r3 = client.post(
        "/api/v1/ai/copilot/chat",
        headers=h_staff,
        json={"session_id": sid, "message": "帮我写一份今天工作日报推到飞书", "channel": "h5"},
    )
    assert r3.status_code == 200, r3.text
    feishu_cards = [c for c in r3.json()["action_cards"] if c["type"] == "push_feishu_report"]
    assert len(feishu_cards) == 1 and len(feishu_cards[0]["report_content"]) > 30

    r4 = client.post(
        "/api/v1/ai/copilot/chat",
        headers=h_staff,
        json={"session_id": sid, "message": "出3道知识库模拟考核题测测我", "channel": "h5"},
    )
    assert r4.status_code == 200, r4.text
    quiz_cards = [c for c in r4.json()["action_cards"] if c["type"] == "practice_quiz"]
    assert len(quiz_cards) == 1 and len(quiz_cards[0]["questions"]) == 3

    # Verify persistent multi-turn history saved in DB (4 user + 4 assistant = 8 messages)
    hist = client.get(f"/api/v1/ai/copilot/sessions/{sid}", headers=h_staff).json()
    assert len(hist["messages"]) == 8

    # Personal Feishu binding check
    fb = client.get("/api/v1/ai/copilot/feishu-binding", headers=h_staff)
    assert fb.status_code == 200
    assert fb.json()["username"] == "staff01"

    # Admin Copilot global risk & workload query
    ra = client.post("/api/v1/ai/copilot/chat", headers=h_admin, json={"message": "总结今天全平台最紧急的风险和逾期单", "channel": "admin"})
    assert ra.status_code == 200
    assert any(t["tool"] == "query_platform_overview" for t in ra.json()["tool_traces"])

    # 2. RAG Knowledge-Base Employee Exam: staff forbidden from issuing -> admin issues -> staff submits -> AI grades -> admin views
    assert client.post("/api/v1/exams/generate-and-assign", headers=h_staff, json={"title": "越权考核"}).status_code == 403

    issued = client.post(
        "/api/v1/exams/generate-and-assign",
        headers=h_admin,
        json={"title": "直流桩过温与特巡专项考核", "category": "全部知识库", "question_count": 4, "pass_score": 80},
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["question_count"] == 4
    assert issued.json()["assigned_count"] >= 10

    my_exams = client.get("/api/v1/exams/my", headers=h_staff).json()
    assert my_exams["pending_count"] >= 1
    target_ex = my_exams["items"][0]
    assert all("answer" not in q for q in target_ex["questions"])  # Answers hidden before submission!

    answers = {}
    for q in target_ex["questions"]:
        answers[q["id"]] = "B" if q["q_type"] == "single" else "先断电挂牌验电，清理防尘滤网和风道检查风机转速，满载复测模块温度低于78℃后拍照留档。"
    graded = client.post(f"/api/v1/exams/{target_ex['id']}/submit", headers=h_staff, json={"answers": answers})
    assert graded.status_code == 200, graded.text
    assert graded.json()["score"] >= 60
    assert len(graded.json()["grading_detail"]) == 4

    ov = client.get("/api/v1/exams/admin/overview", headers=h_admin).json()
    assert ov["kpis"]["completed_count"] >= 1 and ov["kpis"]["avg_score"] is not None
