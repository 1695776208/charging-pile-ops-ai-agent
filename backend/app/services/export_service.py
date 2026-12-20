from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


def _style_sheet(ws, headers: list[str], rows: list[list[Any]]) -> None:
    header_fill = PatternFill(start_color="1677FF", end_color="1677FF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24

    for row in rows:
        ws.append([str(v) if isinstance(v, (dict, list)) else v for v in row])

    for col in ws.columns:
        max_len = 12
        col_letter = col[0].column_letter
        for cell in col:
            val_len = len(str(cell.value or ""))
            max_len = max(max_len, min(val_len + 4, 48))
        ws.column_dimensions[col_letter].width = max_len


def build_work_order_excel(work_order: dict[str, Any], subtasks: list[dict[str, Any]], records: list[dict[str, Any]]) -> bytes:
    wb = Workbook()
    ws_main = wb.active
    ws_main.title = "工单主表信息"
    _style_sheet(
        ws_main,
        ["字段", "内容"],
        [
            ["工单编号", work_order.get("order_no")],
            ["工单名称", work_order.get("order_name")],
            ["工单类型", work_order.get("order_type")],
            ["所属项目", work_order.get("project_name", "")],
            ["所属站点", work_order.get("station_name", "")],
            ["站点地点", work_order.get("station_address", "")],
            ["工单状态", work_order.get("status")],
            ["时间状态", work_order.get("time_status")],
            ["巡检人员", work_order.get("inspector_name", "")],
            ["巡检起止日期", f"{work_order.get('inspect_start_date')} ~ {work_order.get('inspect_end_date')}"],
            ["巡检频率/次数", f"{work_order.get('inspect_frequency')} / {work_order.get('inspect_count')}次"],
            ["规则版本", work_order.get("rule_version", "v1.0.0")],
            ["备注", work_order.get("remark", "")],
        ],
    )

    ws_sub = wb.create_sheet("作业子任务明细")
    _style_sheet(
        ws_sub,
        ["序号", "站点名称", "计划日期", "状态", "是否锁定", "完成时间"],
        [
            [s.get("sequence"), s.get("station_name", s.get("station_id")), s.get("plan_date"), s.get("status"), "是" if s.get("is_locked") else "否", s.get("completed_at") or ""]
            for s in subtasks
        ],
    )

    ws_rec = wb.create_sheet("巡检录入记录")
    _style_sheet(
        ws_rec,
        ["记录ID", "签到位置", "签到时间", "签退时间", "异常项数", "200字备注", "图片数"],
        [
            [r.get("id"), r.get("checkin_location", ""), r.get("checkin_time", ""), r.get("checkout_time", ""), r.get("abnormal_count", 0), r.get("remark", ""), len(r.get("images") or [])]
            for r in records
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_asset_ledger_excel(stations: list[dict[str, Any]], piles: list[dict[str, Any]]) -> bytes:
    wb = Workbook()
    ws_st = wb.active
    ws_st.title = "站台台账"
    _style_sheet(
        ws_st,
        ["站点编码", "站点名称", "所属项目", "地址", "地形", "充电桩数", "充电枪数量", "灭火器状态", "灭火器明细(规格/生产日期)", "球机数量", "枪机数量", "监控密码"],
        [
            [
                s.get("station_code"),
                s.get("station_name"),
                s.get("project_name", ""),
                s.get("address", ""),
                s.get("terrain_type", ""),
                s.get("pile_count", 0),
                s.get("gun_count", 0),
                s.get("extinguisher_status", "无"),
                "; ".join([f"{e.get('spec','')}/{e.get('manufacture_date','')}" for e in (s.get("extinguisher_items") or [])]) or "无",
                s.get("camera_dome_count", 0),
                s.get("camera_bullet_count", 0),
                s.get("camera_password", ""),
            ]
            for s in stations
        ],
    )

    ws_p = wb.create_sheet("充电桩台账")
    _style_sheet(
        ws_p,
        ["资产码", "充电桩名称", "所属站点", "设备类型", "额定功率(kW)", "充电枪数", "厂商", "型号", "运行状态"],
        [
            [
                p.get("asset_code"),
                p.get("pile_name"),
                p.get("station_name", ""),
                p.get("pile_type", ""),
                p.get("rated_power_kw", 0),
                p.get("gun_count", 2),
                p.get("manufacturer", ""),
                p.get("model_no", ""),
                p.get("status", ""),
            ]
            for p in piles
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_statistics_excel(stats: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "工单与运维统计报表"
    summary = stats.get("summary", {})
    _style_sheet(
        ws,
        ["指标名称", "统计值"],
        [
            ["统计年月", stats.get("year_month", "全部")],
            ["工单总数", summary.get("total_orders", 0)],
            ["待办工单", summary.get("pending_orders", 0)],
            ["已办工单", summary.get("completed_orders", 0)],
            ["完成率(%)", summary.get("completion_rate", 0)],
            ["逾期工单数", summary.get("overdue_orders", 0)],
            ["逾期率(%)", summary.get("overdue_rate", 0)],
        ],
    )

    ws2 = wb.create_sheet("五类工单数量分布")
    _style_sheet(
        ws2,
        ["工单类型", "工单数量"],
        [[k, v] for k, v in (stats.get("order_type_distribution") or {}).items()],
    )

    ws3 = wb.create_sheet("项目与站点排名")
    rows = [["项目工单排名", r["name"], r["count"]] for r in (stats.get("project_ranking") or [])]
    rows += [["站点消缺工单排名", r["name"], r["count"]] for r in (stats.get("station_defect_ranking") or [])]
    _style_sheet(ws3, ["榜单类型", "名称", "工单数"], rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
