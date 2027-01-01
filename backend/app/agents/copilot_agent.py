from __future__ import annotations

import asyncio
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, AsyncIterator, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.exam_service import exam_service
from app.agents.intent_router import charging_intent_router
from app.agents.llm_client import clean_plain_text, llm_gateway
from app.core.config import get_settings
from app.core.security import CurrentUserContext
from app.mcp_server.ops_mcp import ops_mcp_server
from app.models.entities import (
    AIChatMessage,
    AIChatSession,
    AIExamAssignment,
    AIExamPaper,
    FaultReport,
    InspectionRecord,
    LeaveRequest,
    Role,
    Station,
    SysParam,
    User,
    WorkOrder,
)
from app.rag.engine import rag_engine
from app.services.integration_service import haversine_meters, integration_service
from app.services.notification_service import notification_service

TOOL_LABELS: dict[str, str] = {
    "rag_search_knowledge": "RAG 知识库检索",
    "get_weather_advisory": "MCP 实时天气预警",
    "plan_station_route": "MCP 高德单站路线",
    "get_power_market_tariff": "MCP 实时分时电价",
    "get_station_equipment_health": "MCP 站点设备健康",
    "get_energy_storage_realtime": "MCP 电站实时遥测",
    "query_my_performance": "个人业绩与团队排名",
    "query_my_work_orders": "个人在手工单查询",
    "plan_my_multi_stop_route": "多单串联高德路线规划",
    "query_my_leave_status": "个人请假审批进度",
    "prepare_leave_draft": "生成请假确认卡",
    "prepare_feishu_work_report": "生成飞书工作汇报数据",
    "start_practice_quiz": "知识库模拟考核出题",
    "query_platform_overview": "全平台大盘与风险扫描",
    "query_team_workload_ranking": "12人团队忙闲与业绩排行",
    "query_exam_overview": "全员技能考核统计",
}


async def get_user_feishu_binding(db: AsyncSession, user: CurrentUserContext) -> dict[str, Any]:
    """读取用户个人飞书绑定配置；李明(staff01)与管理员默认预绑 .env 中的飞书机器人开箱即用。"""
    settings = get_settings()
    row = (await db.execute(select(SysParam).where(SysParam.param_key == "user_feishu_bindings"))).scalar_one_or_none()
    bindings = (row.param_value or {}) if row else {}
    saved = bindings.get(user.id) or bindings.get(user.username) or {}

    default_url = settings.FEISHU_WEBHOOK_URL or ""
    dm_ready = bool(settings.FEISHU_APP_ID and settings.FEISHU_APP_SECRET)
    default_dm_target = settings.FEISHU_PERSONAL_CHAT_ID or ""
    auto_dm = user.username == "staff01" and dm_ready and bool(default_dm_target)
    auto_webhook = user.username in ("staff01", "admin") and bool(default_url)

    if saved:
        mode = saved.get("mode") or ("dm" if (saved.get("open_id") and dm_ready) else "webhook")
        webhook_url = saved.get("webhook_url", "")
        webhook_secret = saved.get("webhook_secret", "")
        open_id = saved.get("open_id", "")
        alias = saved.get("alias") or f"{user.real_name}个人飞书"
    elif auto_dm:
        mode = "dm"
        webhook_url = default_url
        webhook_secret = ""
        open_id = default_dm_target
        alias = f"{user.real_name}个人飞书私聊"
    elif auto_webhook:
        mode = "webhook"
        webhook_url = default_url
        webhook_secret = ""
        open_id = ""
        alias = f"{user.real_name}飞书机器人"
    else:
        mode = "webhook"
        webhook_url = ""
        webhook_secret = ""
        open_id = ""
        alias = "未绑定"

    is_bound = bool(open_id and dm_ready) if mode == "dm" else bool(webhook_url)
    return {
        "user_id": user.id,
        "username": user.username,
        "real_name": user.real_name,
        "mode": mode,
        "alias": alias,
        "webhook_url": webhook_url,
        "webhook_secret": webhook_secret,
        "open_id": open_id,
        "app_dm_ready": dm_ready,
        "is_bound": is_bound,
        "is_default_prebound": (not saved) and (auto_dm or auto_webhook),
    }


async def save_user_feishu_binding(
    db: AsyncSession,
    user: CurrentUserContext,
    *,
    mode: str = "webhook",
    webhook_url: str = "",
    webhook_secret: str = "",
    open_id: str = "",
    alias: str = "",
) -> dict[str, Any]:
    row = (await db.execute(select(SysParam).where(SysParam.param_key == "user_feishu_bindings"))).scalar_one_or_none()
    if not row:
        row = SysParam(
            param_key="user_feishu_bindings",
            param_name="员工个人飞书推送绑定",
            param_value={},
            category="integration",
            description="员工个人飞书 Webhook 或企业应用 open_id 单聊绑定配置",
            updated_by=user.real_name,
        )
        db.add(row)
    cur = dict(row.param_value or {})
    cur[user.id] = {
        "mode": "dm" if mode == "dm" else "webhook",
        "webhook_url": webhook_url.strip(),
        "webhook_secret": webhook_secret.strip(),
        "open_id": open_id.strip(),
        "alias": alias.strip() or f"{user.real_name}个人飞书",
        "updated_at": datetime.utcnow().isoformat(),
    }
    row.param_value = cur
    row.updated_by = user.real_name
    await db.commit()
    return await get_user_feishu_binding(db, user)


class OpsCopilotAgent:
    """多轮滑动窗口记忆 + 滚动摘要上下文压缩 + RBAC 权限隔离 + ReAct Tool-Calling 智能运维 Copilot Agent。"""

    SLIDING_WINDOW_SIZE = 6  # 最近 6 条消息（3 轮完整问答）原样保真进入滑动窗口
    MAX_MSG_CHARS = 1200
    MAX_TOOL_CHARS = 3500
    MAX_SUMMARY_CHARS = 460

    @classmethod
    def build_memory_state(
        cls,
        *,
        total_messages: int,
        compressed_messages: int,
        memory_summary: str,
        raw_overflow_chars: int = 0,
    ) -> dict[str, Any]:
        active_window = min(total_messages, cls.SLIDING_WINDOW_SIZE)
        summary_clean = (memory_summary or "").strip()
        comp_cnt = max(0, int(compressed_messages or 0))
        saved_chars = max(0, raw_overflow_chars - len(summary_clean)) if (comp_cnt > 0 and raw_overflow_chars > 0) else (comp_cnt * 180 if comp_cnt > 0 else 0)
        return {
            "strategy": "sliding_window_rolling_summary",
            "window_size": cls.SLIDING_WINDOW_SIZE,
            "active_window_messages": active_window,
            "total_messages": total_messages,
            "compressed_messages": comp_cnt,
            "compression_active": comp_cnt > 0 and bool(summary_clean),
            "memory_summary": summary_clean,
            "estimated_chars_saved": saved_chars,
        }

    @classmethod
    def _deterministic_compress(cls, existing_summary: str, delta_msgs: list[AIChatMessage]) -> str:
        """离线/高速确定性滚动摘要压缩兜底：抽取早期轮次的用户诉求与关键事实结论。"""
        bullets: list[str] = []
        if existing_summary.strip():
            bullets.append(existing_summary.strip()[:200])
        i = 0
        while i < len(delta_msgs):
            m = delta_msgs[i]
            if m.role == "user":
                q = re.sub(r"\s+", " ", (m.content or "").strip())[:60]
                a = ""
                if i + 1 < len(delta_msgs) and delta_msgs[i + 1].role == "assistant":
                    a_raw = re.sub(r"\s+", " ", (delta_msgs[i + 1].content or "").strip())
                    a = a_raw[:95]
                    i += 1
                bullets.append(f"• 曾问「{q}」→ 结论：{a}" if a else f"• 曾问「{q}」")
            i += 1
        merged = "\n".join(bullets)
        return merged[: cls.MAX_SUMMARY_CHARS]

    async def _compress_overflow_memory(
        self,
        session: AIChatSession,
        all_prev_msgs: list[AIChatMessage],
    ) -> tuple[list[AIChatMessage], str, int, int]:
        """
        滑动窗口 + 滚动摘要上下文压缩：
        - 最近 SLIDING_WINDOW_SIZE 条消息原样保留在滑动窗口，确保近轮指代与细节 100% 准确；
        - 滑出窗口的早期历史增量压缩进 session.memory_summary，避免长对话撑爆 Context Window。
        """
        keep_prev = max(2, self.SLIDING_WINDOW_SIZE - 2)
        if len(all_prev_msgs) <= keep_prev:
            return all_prev_msgs, (session.memory_summary or ""), int(session.compressed_msg_count or 0), 0

        overflow = all_prev_msgs[:-keep_prev]
        window_msgs = all_prev_msgs[-keep_prev:]
        raw_overflow_chars = sum(len(m.content or "") for m in overflow)
        already_compressed = int(session.compressed_msg_count or 0)
        summary = (session.memory_summary or "").strip()

        if len(overflow) > already_compressed:
            delta = overflow[already_compressed:]
            # 尝试使用在线 LLM 生成高信息密度滚动摘要；不可用或超时则瞬切确定性摘要
            delta_lines = [
                f"{'用户' if m.role == 'user' else '助手'}：{(m.content or '').strip()[:260]}"
                for m in delta
            ]
            compress_prompt = (
                "你是上下文记忆压缩器。请把「已有摘要」和「新滑出窗口的早期对话」合并压缩成 180~320 字以内的结构化中文事实摘要，"
                "务必保留关键站点名、故障码、人员姓名、核心数字结论与用户偏好，删除客套话，分 2~4 条简洁要点输出。\n\n"
                f"【已有摘要】\n{summary or '（无）'}\n\n"
                f"【新滑出窗口的早期对话】\n" + "\n".join(delta_lines)
            )
            compressed_text = ""
            try:
                resp = await llm_gateway.chat_with_tools(
                    messages=[
                        {"role": "system", "content": "你只输出精炼中文事实摘要要点，不输出寒暄或 Markdown 代码块。"},
                        {"role": "user", "content": compress_prompt},
                    ],
                    tools=[],
                )
                if resp and (resp.get("content") or "").strip():
                    compressed_text = clean_plain_text(resp["content"], max_len=self.MAX_SUMMARY_CHARS)
            except Exception:
                compressed_text = ""

            if not compressed_text:
                compressed_text = self._deterministic_compress(summary, delta)

            summary = compressed_text
            session.memory_summary = summary
            session.compressed_msg_count = len(overflow)

        return window_msgs, summary, int(session.compressed_msg_count or 0), raw_overflow_chars

    def _build_tool_schemas(self, user: CurrentUserContext) -> list[dict[str, Any]]:
        is_admin = user.data_scope in ("platform", "project", "station")
        tools: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": "rag_search_knowledge",
                    "description": "【运维/安全/故障/规范/价格/车型充电问题必调】检索本平台 RAG V3 运维知识库（含国标规范、故障码台账、储能消防红线、备件规格、巡检制度与权限采购底价）。凡涉及设备故障、大白话现场异常（冒烟/起火/插枪无反应/过温/跳闸）、消防处置、备件底价、巡检周期制度，或特斯拉/蔚来/比亚迪等外部品牌问题，必须先调用本工具查证，严禁跳过本工具直接凭通用记忆作答！",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "必须完整保留用户原始问句及所有品牌名/型号/故障码/限定词（严禁删掉特斯拉、蔚来、NACS、底价等关键限定词）"},
                            "category": {"type": "string", "description": "可选分类：故障案例库/设备手册/SOP知识库/运维制度"},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_weather_advisory",
                    "description": "调用标准 MCP 实时气象工具（高德/Open-Meteo）查询上海、深圳等城市实时气温、天气与特巡预警。",
                    "parameters": {
                        "type": "object",
                        "properties": {"region": {"type": "string", "default": "上海市", "description": "城市名，如上海市、深圳市"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_power_market_tariff",
                    "description": "调用标准 MCP 分时电价工具查询上海/广东/浙江当前北京时间处于尖峰/峰/平/谷及检修窗口建议。",
                    "parameters": {
                        "type": "object",
                        "properties": {"region": {"type": "string", "default": "上海市"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_station_equipment_health",
                    "description": (
                        "调用标准 MCP 设备健康工具查询站点充电桩在线率、故障数及逾期工单（管理员留空可查全平台，一线员工仅限查本人驻点或名下在手工单涉及的站点）。"
                        if is_admin
                        else "调用标准 MCP 设备健康工具查询【本人驻点或本人当前在手工单涉及站点】的充电桩状态（严禁用于查询全平台或他人片区站点数据）。"
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {"station_name": {"type": "string", "description": "站点关键字，如张江、虹桥；一线员工留空仅查本人驻点"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_energy_storage_realtime",
                    "description": (
                        "调用标准 MCP 电站状态工具查询任意站点充放电功率、负荷率、SOC、SOH 与温升。"
                        if is_admin
                        else "调用标准 MCP 电站状态工具查询【本人驻点或本人在手工单涉及站点】的储能运行遥测（严禁跨站越权查询全平台电站）。"
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {"station_name": {"type": "string", "description": "本人驻点或负责站点关键字"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "plan_station_route",
                    "description": "调用标准 MCP 高德驾车规划工具计算到单个指定充电站点的真实驾车公里数、耗时、红绿灯与导航链接。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "station_name": {"type": "string", "description": "目标站点关键字，如张江、虹桥、临港、嘉定、南山"},
                        },
                        "required": ["station_name"],
                    },
                },
            },
        ]

        # 个人员工工具（所有登录用户均可查自己，个人账号只能查自己，严格防越权）
        tools.extend(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "query_my_performance",
                        "description": "查询当前登录员工本人的真实运维业绩：完工工单数、在手待办、完成率、巡检记录、上报故障数、技能考核平均分及在团队中的排名。",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "query_my_work_orders",
                        "description": "查询当前登录员工本人名下所有未完成/待接单/紧急/近期工单明细。",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "plan_my_multi_stop_route",
                        "description": "为当前员工规划多站串联最优跑单路线！自动读取手头多个待办工单（或用户指定的多个站点），按紧急度与最短路径排序，并逐段调用高德实时驾车 API 算出总里程、总耗时、红绿灯与逐站导航。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "station_names": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "可选：用户明确提到的多个站点名称关键字；不传则自动读取该员工手头所有待办工单站点",
                                }
                            },
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "query_my_leave_status",
                        "description": "查询当前登录员工本人的请假记录与审批状态。",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "prepare_leave_draft",
                        "description": "当员工表达想要请假时，整理请假类型、起止日期和事由，生成一张可一键确认提交的请假草稿卡片（不会擅自直接提交）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "leave_type": {"type": "string", "default": "事假", "description": "事假/病假/调休/年假"},
                                "start_date": {"type": "string", "description": "开始日期 YYYY-MM-DD"},
                                "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                                "reason": {"type": "string", "description": "请假事由"},
                            },
                            "required": ["reason"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "prepare_feishu_work_report",
                        "description": "当用户想生成工作汇报、日报、周报、月度总结并发送到个人飞书时调用！先拉取本人真实业绩、工单、故障与考核数据，并返回飞书绑定状态与推送卡片。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "report_style": {"type": "string", "default": "工作日报", "description": "用户想要的汇报风格，如：简短日报/正式周报/给领导看的月度业绩总结/3点精炼汇报"},
                            },
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "start_practice_quiz",
                        "description": "当员工想在 AI 助手里做知识库模拟考核/刷题自测时调用！基于 RAG 知识库现场生成 3 道模拟自测题卡片。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "topic": {"type": "string", "default": "", "description": "可选考核主题，如过温、液冷、特巡、BMS、制度"},
                                "count": {"type": "integer", "default": 3},
                            },
                        },
                    },
                },
            ]
        )

        # 平台管理员专属全局工具（物理 RBAC 隔离：一线员工账号绝不挂载！）
        if is_admin:
            tools.extend(
                [
                    {
                        "type": "function",
                        "function": {
                            "name": "query_platform_overview",
                            "description": "【仅管理员】查询全平台工单统计、逾期工单明细、待核查危急故障、各站点消缺排名与灭火器合规隐患。",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "query_team_workload_ranking",
                            "description": "【仅管理员】查询全部 12 名一线运维师傅当前在手单量、累计完工、完成率、休假状态及谁最忙/谁最空闲。",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "query_exam_overview",
                            "description": "【仅管理员】查询全员知识库技能考核的下发试卷数、已考/待考人数、平均分、通过率与薄弱知识点。",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    },
                ]
            )

        return tools

    async def _find_station_by_name(self, db: AsyncSession, name: str) -> Optional[Station]:
        stations = (await db.execute(select(Station))).scalars().all()
        if not name:
            return stations[0] if stations else None
        kw = name.strip()
        for s in stations:
            if kw in s.station_name or kw in (s.address or "") or kw in s.station_code:
                return s
        return stations[0] if stations else None

    async def _allowed_staff_station_ids(self, db: AsyncSession, user: CurrentUserContext) -> set[str]:
        """Return station IDs a personal-scope staff member is authorized to inspect (home station + active work orders)."""
        allowed: set[str] = set()
        if user.station_id:
            allowed.add(str(user.station_id))
        active_orders = (
            await db.execute(
                select(WorkOrder.station_id).where(
                    WorkOrder.inspector_id == user.id,
                    WorkOrder.status.in_(["待接单", "待完成", "已退回"]),
                )
            )
        ).scalars().all()
        for sid in active_orders:
            if sid:
                allowed.add(str(sid))
        return allowed

    async def _compute_my_performance(self, db: AsyncSession, user: CurrentUserContext) -> dict[str, Any]:
        # 统计全部 personal 角色工程师的完工与完成率用于真实团队排名
        roles = (await db.execute(select(Role).where(Role.data_scope == "personal"))).scalars().all()
        role_ids = [r.id for r in roles]
        all_staff = (await db.execute(select(User).where(User.role_id.in_(role_ids), User.is_active == True))).scalars().all()  # noqa: E712
        all_orders = (await db.execute(select(WorkOrder))).scalars().all()
        my_insp = (await db.execute(select(InspectionRecord).where(InspectionRecord.inspector_id == user.id))).scalars().all()
        my_faults = (await db.execute(select(FaultReport).where(FaultReport.reporter_id == user.id))).scalars().all()
        my_exams = (
            await db.execute(
                select(AIExamAssignment)
                .where(AIExamAssignment.user_id == user.id)
                .order_by(desc(AIExamAssignment.assigned_at))
            )
        ).scalars().all()

        board = []
        for stf in all_staff:
            u_orders = [o for o in all_orders if o.inspector_id == stf.id and o.status != "已取消"]
            comp = sum(1 for o in u_orders if o.status == "已完成")
            pend = sum(1 for o in u_orders if o.status in ("待接单", "待完成", "已退回"))
            overdue = sum(1 for o in u_orders if o.time_status == "逾期" and o.status not in ("已完成", "已取消"))
            rate = round(comp / max(1, len(u_orders)) * 100, 1) if u_orders else 0.0
            score = comp * 15 + rate * 0.5 - overdue * 10
            board.append(
                {
                    "user_id": stf.id,
                    "real_name": stf.real_name,
                    "total": len(u_orders),
                    "completed": comp,
                    "pending": pend,
                    "overdue": overdue,
                    "completion_rate": rate,
                    "perf_score": round(score, 1),
                }
            )
        board.sort(key=lambda x: (x["completed"], x["completion_rate"], -x["overdue"]), reverse=True)

        my_rank = 1
        my_row = None
        for idx, b in enumerate(board, start=1):
            if b["user_id"] == user.id:
                my_rank = idx
                my_row = b
                break

        if not my_row:
            u_orders = [o for o in all_orders if o.inspector_id == user.id and o.status != "已取消"]
            comp = sum(1 for o in u_orders if o.status == "已完成")
            pend = sum(1 for o in u_orders if o.status in ("待接单", "待完成", "已退回"))
            overdue = sum(1 for o in u_orders if o.time_status == "逾期" and o.status not in ("已完成", "已取消"))
            my_row = {
                "total": len(u_orders),
                "completed": comp,
                "pending": pend,
                "overdue": overdue,
                "completion_rate": round(comp / max(1, len(u_orders)) * 100, 1) if u_orders else 0.0,
            }

        done_exams = [e for e in my_exams if e.status == "已完成" and e.score is not None]
        pending_exams = [e for e in my_exams if e.status == "待作答"]
        avg_exam = round(sum(float(e.score or 0) for e in done_exams) / len(done_exams), 1) if done_exams else None

        team_avg_comp = round(sum(b["completed"] for b in board) / max(1, len(board)), 1)
        team_avg_rate = round(sum(b["completion_rate"] for b in board) / max(1, len(board)), 1)

        return {
            "real_name": user.real_name,
            "total_orders": my_row["total"],
            "completed_orders": my_row["completed"],
            "pending_orders": my_row["pending"],
            "overdue_orders": my_row["overdue"],
            "completion_rate_pct": my_row["completion_rate"],
            "inspection_records_count": len(my_insp),
            "faults_reported_count": len(my_faults),
            "team_rank": my_rank,
            "team_size": max(1, len(board)),
            "team_avg_completed": team_avg_comp,
            "team_avg_completion_rate_pct": team_avg_rate,
            "exams_completed": len(done_exams),
            "exams_pending": len(pending_exams),
            "exam_avg_score": avg_exam,
            "data_source": "database_live",
        }

    async def _execute_tool(
        self,
        db: AsyncSession,
        user: CurrentUserContext,
        tool_name: str,
        args: dict[str, Any],
        action_cards: list[dict[str, Any]],
        *,
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """执行单个工具并返回 (tool_result_dict, trace_dict)。"""
        t0 = time.perf_counter()
        is_admin = user.data_scope in ("platform", "project", "station")

        # 权限硬防线：防止任何越权调用管理员工具
        if tool_name in ("query_platform_overview", "query_team_workload_ranking", "query_exam_overview") and not is_admin:
            res = {"error": "forbidden", "message": "当前账号为一线运维员权限，仅可查询个人业绩、个人工单与公共知识/气象/路线工具。"}
            return res, {
                "tool": tool_name,
                "label": TOOL_LABELS.get(tool_name, tool_name),
                "data_source": "rbac_blocked",
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        result: dict[str, Any] = {}
        data_source = "database_live"

        if tool_name == "rag_search_knowledge":
            q_str = str(args.get("query") or "")
            hits = await rag_engine.search(db, query=q_str, category=args.get("category"), user=user, top_k=3)
            rag_ms = round((time.perf_counter() - t0) * 1000, 1)
            if hits:
                routing_path = hits[0].get("routing_path", "slow_hybrid_rerank")
                data_source = f"rag_v3_{routing_path}"
                result = {
                    "refusal_triggered": False,
                    "routing_path": routing_path,
                    "retrieval_mode": hits[0].get("retrieval_mode"),
                    "hits": [
                        {
                            "doc_code": h.get("doc_code"),
                            "title": h["title"],
                            "version": h.get("version"),
                            "category": h.get("category"),
                            "section_path": h.get("section_path"),
                            "score": h.get("score"),
                            "bm25_score": h.get("bm25_score"),
                            "vector_score": h.get("vector_score"),
                            "rerank_score": h.get("rerank_score"),
                            "snippet": html.unescape(str(h.get("snippet") or ""))[:950],
                        }
                        for h in hits
                    ],
                }
                badge_txt = "精确码快车道" if routing_path == "fast_exact_code" else "并发混合 + BGE 精排"
                # Deduplicate kb_citations card if LLM invokes rag_search_knowledge multiple times in one turn
                action_cards[:] = [c for c in action_cards if c.get("type") != "kb_citations"]
                action_cards.append(
                    {
                        "type": "kb_citations",
                        "title": f"RAG V3 知识库依据（命中 {len(hits)} 条父块 · {rag_ms}ms）",
                        "badge": badge_txt,
                        "routing_path": routing_path,
                        "elapsed_ms": rag_ms,
                        "citations": [
                            {
                                "doc_code": h.get("doc_code"),
                                "title": h["title"],
                                "version": h.get("version") or "v1.0",
                                "category": h.get("category"),
                                "section_path": h.get("section_path") or h["title"],
                                "score": h.get("score"),
                                "rerank_score": h.get("rerank_score"),
                            }
                            for h in hits
                        ],
                    }
                )
            else:
                data_source = "rag_v3_refusal_guard"
                result = {
                    "refusal_triggered": True,
                    "hits": [],
                    "policy": (
                        "已触发 RAG V3 库外安全拒答或 RBAC 权限拦截（返回 0 条）。"
                        "本平台知识库未收录该领域资料，或当前登录角色无权限查阅该保密文档。"
                        "严禁凭大模型通用训练记忆编造任何技术参数、协议配置、采购底价或维修步骤！"
                        "请直接、明确地拒答并说明：本平台知识库未收录相关资料（或当前账号无权限查看），为防止误导已触发安全拒答，建议联系设备厂家或平台管理员核实。"
                    ),
                }
                action_cards.append(
                    {
                        "type": "kb_refusal",
                        "title": f"已触发 RAG V3 安全拒答门禁（0 条命中 · {rag_ms}ms）",
                        "subtitle": "超出本平台光储充国标运维知识库范围，或当前角色无权查看管理员保密文档，已拦截防幻觉。",
                        "badge": "安全门禁",
                    }
                )

        elif tool_name == "get_weather_advisory":
            result = await ops_mcp_server.call_tool(db, "get_weather_advisory", {"region": args.get("region") or "上海市"})
            data_source = result.get("data_source", "amap_weather_live")

        elif tool_name == "get_power_market_tariff":
            result = await ops_mcp_server.call_tool(db, "get_power_market_tariff", {"region": args.get("region") or "上海市"})
            data_source = result.get("data_source", "policy_tariff_schedule")

        elif tool_name == "get_station_equipment_health":
            req_name = str(args.get("station_name") or "").strip()
            if not is_admin:
                allowed_sids = await self._allowed_staff_station_ids(db, user)
                if not req_name:
                    # 一线员工留空查全平台时，严禁返回全平台汇总，只允许查本人驻点
                    if user.station_id:
                        home_st = (await db.execute(select(Station).where(Station.id == user.station_id))).scalar_one_or_none()
                        result = await ops_mcp_server.call_tool(db, "get_station_equipment_health", {"station_id": user.station_id})
                        if home_st:
                            result["station_name"] = home_st.station_name
                        result["rbac_notice"] = "当前账号为一线运维员，无权查看全平台汇总数据，已自动收敛为仅展示你本人驻点站点状态。"
                        data_source = "rbac_station_scoped"
                    else:
                        result = {"error": "forbidden", "message": "一线运维员无权查询全平台站点汇总，请指定你当前负责工单所在的站点。"}
                        data_source = "rbac_blocked"
                else:
                    st = await self._find_station_by_name(db, req_name)
                    if not st or str(st.id) not in allowed_sids:
                        result = {
                            "error": "forbidden",
                            "message": f"越权拦截：一线运维员仅可查阅本人驻点或当前名下在手工单涉及的站点设备状态，无权查看「{req_name}」或全平台数据。",
                        }
                        data_source = "rbac_blocked"
                    else:
                        result = await ops_mcp_server.call_tool(db, "get_station_equipment_health", {"station_id": st.id})
                        result["station_name"] = st.station_name
                        data_source = "rbac_station_scoped"
            else:
                st = await self._find_station_by_name(db, req_name) if req_name else None
                result = await ops_mcp_server.call_tool(db, "get_station_equipment_health", {"station_id": st.id if st else None})
                if st:
                    result["station_name"] = st.station_name
                data_source = result.get("data_source", "database_live")

        elif tool_name == "get_energy_storage_realtime":
            req_name = str(args.get("station_name") or "").strip()
            if not is_admin:
                allowed_sids = await self._allowed_staff_station_ids(db, user)
                st = await self._find_station_by_name(db, req_name) if req_name else (
                    (await db.execute(select(Station).where(Station.id == user.station_id))).scalar_one_or_none()
                    if user.station_id
                    else None
                )
                if not st or str(st.id) not in allowed_sids:
                    result = {
                        "error": "forbidden",
                        "message": f"越权拦截：一线运维员仅可查询本人驻点或本人在手工单站点的储能遥测，无权跨站查阅「{req_name or '全平台'}」数据。",
                    }
                    data_source = "rbac_blocked"
                else:
                    result = await ops_mcp_server.call_tool(db, "get_energy_storage_realtime", {"station_id": st.id})
                    result["station_name"] = st.station_name
                    data_source = "rbac_station_scoped"
            else:
                st = await self._find_station_by_name(db, req_name)
                result = await ops_mcp_server.call_tool(db, "get_energy_storage_realtime", {"station_id": st.id if st else None})
                data_source = result.get("data_source", "telemetry_simulator")

        elif tool_name == "plan_station_route":
            st = await self._find_station_by_name(db, str(args.get("station_name") or ""))
            if not st:
                result = {"error": "未找到匹配的充电站点"}
            else:
                result = await ops_mcp_server.call_tool(
                    db,
                    "plan_station_route",
                    {"station_id": st.id, "origin_lat": origin_lat, "origin_lng": origin_lng},
                )
                data_source = result.get("data_source", "amap_driving_live")
                action_cards.append(
                    {
                        "type": "nav_route",
                        "title": f"高德导航：{result['station_name']}",
                        "subtitle": result.get("route_summary") or f"约 {result['estimated_road_km']} km / {result['estimated_drive_minutes']} 分钟",
                        "badge": "高德实时" if data_source == "amap_driving_live" else "路线规划",
                        "url": result["amap_nav_url"],
                        "station_id": st.id,
                    }
                )

        elif tool_name == "query_my_performance":
            result = await self._compute_my_performance(db, user)
            data_source = "database_live"

        elif tool_name == "query_my_work_orders":
            orders = (
                await db.execute(
                    select(WorkOrder)
                    .where(WorkOrder.inspector_id == user.id, WorkOrder.status.notin_(["已取消"]))
                    .order_by(desc(WorkOrder.created_at))
                    .limit(15)
                )
            ).scalars().all()
            st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
            items = [
                {
                    "id": o.id,
                    "order_no": o.order_no,
                    "order_name": o.order_name,
                    "order_type": o.order_type,
                    "station_name": st_map.get(o.station_id, "未知站点"),
                    "status": o.status,
                    "time_status": o.time_status,
                    "deadline": str(o.inspect_end_date),
                }
                for o in orders
            ]
            active = [x for x in items if x["status"] in ("待接单", "待完成", "已退回")]
            result = {"active_count": len(active), "active_orders": active, "recent_completed_count": sum(1 for x in items if x["status"] == "已完成")}
            if active:
                action_cards.append(
                    {
                        "type": "goto_tab",
                        "tab": "orders",
                        "title": f"去处理我的 {len(active)} 条待办工单",
                        "subtitle": f"最优先：{active[0]['order_name']}（{active[0]['station_name']} · {active[0]['status']}）",
                        "badge": active[0]["time_status"],
                    }
                )

        elif tool_name == "plan_my_multi_stop_route":
            # 多单串联高德真实路线规划！
            all_stations = (await db.execute(select(Station))).scalars().all()
            st_by_id = {s.id: s for s in all_stations}
            req_names: list[str] = [str(x).strip() for x in (args.get("station_names") or []) if str(x).strip()]

            stops: list[dict[str, Any]] = []
            seen_st_ids: set[str] = set()

            if req_names:
                for kw in req_names:
                    for s in all_stations:
                        if (kw in s.station_name or kw in (s.address or "")) and s.id not in seen_st_ids:
                            seen_st_ids.add(s.id)
                            stops.append({"station": s, "priority": 2, "reason": "指定途径站", "order_no": "", "order_type": "巡视"})
                            break
            else:
                my_active = (
                    await db.execute(
                        select(WorkOrder)
                        .where(WorkOrder.inspector_id == user.id, WorkOrder.status.in_(["待接单", "待完成", "已退回"]))
                        .order_by(WorkOrder.inspect_end_date)
                    )
                ).scalars().all()
                for o in my_active:
                    s = st_by_id.get(o.station_id)
                    if not s or s.id in seen_st_ids:
                        continue
                    seen_st_ids.add(s.id)
                    prio = 0 if (o.order_type == "消缺" or o.time_status in ("逾期", "紧急")) else (1 if o.order_type == "特巡" else 2)
                    stops.append(
                        {
                            "station": s,
                            "priority": prio,
                            "reason": f"{o.order_type}·{o.time_status}（{o.order_name}）",
                            "order_no": o.order_no,
                            "order_type": o.order_type,
                        }
                    )

            # 若手头只有 0~1 单，提示当前在手单情况并仍可做单站规划
            if not stops:
                result = {
                    "stop_count": 0,
                    "message": "你当前名下没有未完成工单，无需外出跑单；也可以直接告诉我「帮我规划去张江、虹桥、嘉定的路线」来模拟多站路线规划。",
                }
            else:
                # 确定起点（优先当前 GPS -> 驻点站坐标 -> 城市中心）
                u_obj = (await db.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
                home_st = st_by_id.get(u_obj.station_id) if (u_obj and u_obj.station_id) else None
                first_is_sz = "深圳" in (stops[0]["station"].address or "")
                cur_lat = origin_lat if origin_lat is not None else (home_st.latitude if home_st and ("深圳" in (home_st.address or "")) == first_is_sz else (22.5431 if first_is_sz else 31.2304))
                cur_lng = origin_lng if origin_lng is not None else (home_st.longitude if home_st and ("深圳" in (home_st.address or "")) == first_is_sz else (114.0579 if first_is_sz else 121.4737))
                origin_label = "当前 GPS 定位" if origin_lat is not None else (f"驻点出发（{home_st.station_name}）" if home_st else ("深圳市中心" if first_is_sz else "上海市中心"))

                # 过滤跨省异常（以首站所在城市为主），按优先级 + 最近邻贪心 TSP 排最优顺序
                same_city_stops = [x for x in stops if ("深圳" in (x["station"].address or "")) == first_is_sz] or stops
                ordered: list[dict[str, Any]] = []
                remaining = list(same_city_stops)
                ref_lat, ref_lng = cur_lat, cur_lng
                while remaining:
                    min_p = min(x["priority"] for x in remaining)
                    candidates = [x for x in remaining if x["priority"] == min_p]
                    best = min(
                        candidates,
                        key=lambda x: haversine_meters(ref_lat, ref_lng, x["station"].latitude, x["station"].longitude),
                    )
                    ordered.append(best)
                    remaining.remove(best)
                    ref_lat, ref_lng = best["station"].latitude, best["station"].longitude

                # 逐段调用高德真实驾车规划 API
                legs = []
                total_km = 0.0
                total_min = 0
                total_lights = 0
                live_sources = set()
                leg_lat, leg_lng = cur_lat, cur_lng
                for idx_s, item in enumerate(ordered, start=1):
                    st = item["station"]
                    r = await integration_service.plan_station_route_async(
                        leg_lat,
                        leg_lng,
                        {
                            "id": st.id,
                            "station_name": st.station_name,
                            "address": st.address,
                            "latitude": st.latitude,
                            "longitude": st.longitude,
                            "gun_count": st.gun_count,
                        },
                    )
                    km = float(r.get("estimated_road_km", 0))
                    mins = int(r.get("estimated_drive_minutes", 0))
                    lights = int(r.get("traffic_lights") or 0)
                    total_km += km
                    total_min += mins
                    total_lights += lights
                    live_sources.add(r.get("data_source", "haversine_fallback"))
                    legs.append(
                        {
                            "seq": idx_s,
                            "station_id": st.id,
                            "station_name": st.station_name,
                            "reason": item["reason"],
                            "order_no": item["order_no"],
                            "road_km": km,
                            "drive_minutes": mins,
                            "traffic_lights": r.get("traffic_lights"),
                            "route_summary": r.get("route_summary"),
                            "amap_nav_url": r.get("amap_nav_url"),
                            "data_source": r.get("data_source"),
                        }
                    )
                    leg_lat, leg_lng = st.latitude, st.longitude

                data_source = "amap_driving_live" if "amap_driving_live" in live_sources else next(iter(live_sources), "haversine_fallback")
                result = {
                    "origin": origin_label,
                    "stop_count": len(legs),
                    "total_road_km": round(total_km, 2),
                    "total_drive_minutes": total_min,
                    "total_traffic_lights": total_lights,
                    "legs": legs,
                    "data_source": data_source,
                }
                action_cards.append(
                    {
                        "type": "multi_stop_route",
                        "title": f"最优跑单路线（共 {len(legs)} 站 · {round(total_km, 1)} km / 约 {total_min} 分钟）",
                        "badge": "高德实时路况" if data_source == "amap_driving_live" else "智能排序",
                        "origin": origin_label,
                        "legs": legs,
                    }
                )

        elif tool_name == "query_my_leave_status":
            leaves = (
                await db.execute(select(LeaveRequest).where(LeaveRequest.user_id == user.id).order_by(desc(LeaveRequest.created_at)).limit(5))
            ).scalars().all()
            result = {
                "count": len(leaves),
                "items": [
                    {
                        "leave_type": l.leave_type,
                        "start_date": str(l.start_date),
                        "end_date": str(l.end_date),
                        "reason": l.reason,
                        "status": l.status,
                        "reassigned": l.reassigned,
                    }
                    for l in leaves
                ],
            }

        elif tool_name == "prepare_leave_draft":
            tomorrow = date.today() + timedelta(days=1)
            s_date = str(args.get("start_date") or tomorrow)
            e_date = str(args.get("end_date") or s_date)
            ltype = str(args.get("leave_type") or "事假")
            reason = str(args.get("reason") or "个人事务请假")
            result = {
                "leave_type": ltype,
                "start_date": s_date,
                "end_date": e_date,
                "reason": reason,
                "note": "已生成请假确认卡，需员工本人点击确认按钮后正式提交审批。",
            }
            action_cards.append(
                {
                    "type": "confirm_leave",
                    "title": f"确认提交请假申请（{ltype}）",
                    "subtitle": f"{s_date} 至 {e_date} · 事由：{reason}",
                    "badge": "待你确认",
                    "payload": {"leave_type": ltype, "start_date": s_date, "end_date": e_date, "reason": reason},
                }
            )

        elif tool_name == "prepare_feishu_work_report":
            perf = await self._compute_my_performance(db, user)
            orders = (
                await db.execute(select(WorkOrder).where(WorkOrder.inspector_id == user.id).order_by(desc(WorkOrder.created_at)).limit(8))
            ).scalars().all()
            st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
            binding = await get_user_feishu_binding(db, user)
            style = str(args.get("report_style") or "工作日报")
            result = {
                "report_style": style,
                "performance": perf,
                "recent_orders": [
                    {
                        "order_name": o.order_name,
                        "order_type": o.order_type,
                        "station": st_map.get(o.station_id, "充电站"),
                        "status": o.status,
                    }
                    for o in orders[:6]
                ],
                "feishu_binding": {
                    "is_bound": binding["is_bound"],
                    "alias": binding["alias"],
                    "mode": binding["mode"],
                },
            }
            data_source = "database_live+feishu"
            # 先挂载一个占位卡片，待最终 LLM 生成完整汇报正文后自动把正文填进卡片 payload！
            action_cards.append(
                {
                    "type": "push_feishu_report",
                    "title": f"【{user.real_name} · {style}】{date.today()}",
                    "subtitle": f"目标：{binding['alias']}（{'已绑定 ✅' if binding['is_bound'] else '请先绑定飞书'}）",
                    "badge": "一键推飞书",
                    "is_bound": binding["is_bound"],
                    "report_title": f"【{user.real_name} · {style}】{date.today()}",
                    "report_content": "",  # 将自动填入 AI 生成的最终汇报正文
                }
            )

        elif tool_name == "start_practice_quiz":
            topic = str(args.get("topic") or "")
            cnt = max(2, min(5, int(args.get("count") or 3)))
            questions, doc_titles = await exam_service.generate_questions_from_kb(
                db,
                category="全部知识库",
                question_count=cnt,
                include_short_answer=False,
                focus_topic=topic,
            )
            result = {"question_count": len(questions), "source_docs": doc_titles, "topics": [q["topic"] for q in questions]}
            data_source = "rag_exam_engine"
            action_cards.append(
                {
                    "type": "practice_quiz",
                    "title": f"知识库模拟自测（共 {len(questions)} 题）",
                    "subtitle": f"出处：{'、'.join(doc_titles[:2])}",
                    "badge": "互动刷题",
                    "questions": questions,
                }
            )

        elif tool_name == "query_platform_overview":
            orders = (await db.execute(select(WorkOrder))).scalars().all()
            faults = (await db.execute(select(FaultReport))).scalars().all()
            stations = (await db.execute(select(Station))).scalars().all()
            st_map = {s.id: s.station_name for s in stations}
            overdue = [
                {"order_no": o.order_no, "order_name": o.order_name, "station": st_map.get(o.station_id, ""), "status": o.status}
                for o in orders
                if o.time_status == "逾期" and o.status not in ("已完成", "已取消")
            ]
            unverified = [
                {"fault_no": f.fault_no, "level": f.fault_level, "station": st_map.get(f.station_id, ""), "desc": f.description[:60]}
                for f in faults
                if f.status == "待核查"
            ]
            missing_ext = [s.station_name for s in stations if s.extinguisher_status == "无"]
            result = {
                "total_orders": len(orders),
                "unassigned_orders": sum(1 for o in orders if o.status == "待派单"),
                "completed_orders": sum(1 for o in orders if o.status == "已完成"),
                "overdue_count": len(overdue),
                "overdue_list": overdue[:5],
                "pending_faults_count": len(unverified),
                "pending_faults": unverified[:5],
                "missing_extinguisher_stations": missing_ext,
            }
            if unverified:
                action_cards.append(
                    {"type": "admin_nav", "path": "/faults", "title": f"去核查 {len(unverified)} 起待核查故障", "subtitle": unverified[0]["desc"], "badge": "故障管理"}
                )
            if result["unassigned_orders"] > 0 or overdue:
                action_cards.append(
                    {"type": "admin_nav", "path": "/ai-schedule", "title": "去 AI 一键排单", "subtitle": f"当前待派 {result['unassigned_orders']} 单 · 逾期 {len(overdue)} 单", "badge": "AI 调度"}
                )

        elif tool_name == "query_team_workload_ranking":
            roles = (await db.execute(select(Role).where(Role.data_scope == "personal"))).scalars().all()
            role_ids = [r.id for r in roles]
            staffs = (await db.execute(select(User).where(User.role_id.in_(role_ids), User.is_active == True))).scalars().all()  # noqa: E712
            orders = (await db.execute(select(WorkOrder))).scalars().all()
            st_map = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
            rows = []
            for stf in staffs:
                uo = [o for o in orders if o.inspector_id == stf.id and o.status != "已取消"]
                pend = sum(1 for o in uo if o.status in ("待接单", "待完成", "已退回"))
                comp = sum(1 for o in uo if o.status == "已完成")
                rows.append(
                    {
                        "name": stf.real_name,
                        "station": st_map.get(stf.station_id, "机动组"),
                        "shift_status": "休假中" if stf.shift_status == "leave" else "在岗",
                        "pending_orders": pend,
                        "completed_orders": comp,
                        "completion_rate_pct": round(comp / max(1, len(uo)) * 100, 1) if uo else 0.0,
                    }
                )
            rows.sort(key=lambda x: x["pending_orders"], reverse=True)
            available = [r for r in rows if r["shift_status"] == "在岗"]
            available.sort(key=lambda x: x["pending_orders"])
            result = {
                "team_size": len(rows),
                "busiest_top3": rows[:3],
                "most_available_top3": available[:3],
                "on_leave": [r["name"] for r in rows if r["shift_status"] == "休假中"],
                "all_staff": rows,
            }

        elif tool_name == "query_exam_overview":
            papers = (await db.execute(select(AIExamPaper).order_by(desc(AIExamPaper.created_at)).limit(10))).scalars().all()
            asgns = (await db.execute(select(AIExamAssignment))).scalars().all()
            done = [a for a in asgns if a.status == "已完成" and a.score is not None]
            passed = [a for a in done if a.passed]
            weak_cnt: dict[str, int] = {}
            for a in done:
                for wt in a.weak_topics or []:
                    weak_cnt[wt] = weak_cnt.get(wt, 0) + 1
            result = {
                "paper_count": len(papers),
                "total_assigned": len(asgns),
                "completed_count": len(done),
                "pending_count": len(asgns) - len(done),
                "avg_score": round(sum(float(a.score or 0) for a in done) / len(done), 1) if done else None,
                "pass_rate_pct": round(len(passed) / len(done) * 100, 1) if done else None,
                "top_weak_topics": sorted(weak_cnt.items(), key=lambda x: x[1], reverse=True)[:3],
            }
            action_cards.append(
                {"type": "admin_nav", "path": "/system-hub?tab=exams", "title": "打开员工技能考核大盘", "subtitle": f"已下发 {len(papers)} 套试卷 · 待考 {len(asgns) - len(done)} 人次", "badge": "员工考核"}
            )

        else:
            result = {"error": f"Unknown tool: {tool_name}"}

        trace = {
            "tool": tool_name,
            "label": TOOL_LABELS.get(tool_name, tool_name),
            "data_source": data_source,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        return result, trace

    async def _deterministic_fallback_chat(
        self,
        db: AsyncSession,
        user: CurrentUserContext,
        message_text: str,
        *,
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], str]:
        """当离线或关闭在线 LLM 时的确定性多工具路由兜底，确保所有场景均可用。"""
        txt = message_text.strip()
        traces: list[dict[str, Any]] = []
        cards: list[dict[str, Any]] = []
        is_admin = user.data_scope in ("platform", "project", "station")

        # 1. 飞书工作汇报（排除“总结全平台风险”这类管理员大盘查询）
        if any(k in txt for k in ("汇报", "日报", "周报", "月报", "工作总结", "飞书")):
            style = "正式周报" if "周报" in txt else ("月度业绩总结" if "月" in txt else "运维工作日报")
            res, tr = await self._execute_tool(db, user, "prepare_feishu_work_report", {"report_style": style}, cards)
            traces.append(tr)
            p = res["performance"]
            recent = res.get("recent_orders") or []
            order_lines = "\n".join(f"• {o['order_name']}（{o['station']} · {o['status']}）" for o in recent[:4]) or "• 今日站内设备巡视正常"
            exam_line = f"技能考核：已完成 {p['exams_completed']} 次，平均分 {p['exam_avg_score']} 分" if p["exam_avg_score"] is not None else f"技能考核：待考 {p['exams_pending']} 项"
            answer = (
                f"{user.real_name} · {style}（{date.today()}）\n\n"
                f"一、核心业绩指标\n"
                f"• 累计承接工单 {p['total_orders']} 单，已完工 {p['completed_orders']} 单，在手待办 {p['pending_orders']} 单（完成率 {p['completion_rate_pct']}%）\n"
                f"• 团队综合排名：第 {p['team_rank']} / {p['team_size']} 名（团队均值 {p['team_avg_completed']} 单）\n"
                f"• 现场巡检留档 {p['inspection_records_count']} 次，主动上报隐患 {p['faults_reported_count']} 起；{exam_line}\n\n"
                f"二、重点工单进展\n{order_lines}\n\n"
                f"三、下一步计划\n"
                f"• 优先闭环在手紧急工单，按高德规划路线高效执行现场消缺与防凝露特巡。\n\n"
                f"如需调整风格（如更简短/更正式/增加明日计划），直接告诉我即可；确认无误点击下方按钮即可一键推送到飞书！"
            )
            for c in cards:
                if c.get("type") == "push_feishu_report":
                    c["report_content"] = answer
            return answer, traces, cards, "deterministic-copilot"

        # 2. 多单路线规划
        if any(k in txt for k in ("规划路线", "跑单", "顺序", "几个单", "怎么走", "最优路线", "多站")):
            st_kws = [k for k in ("张江", "虹桥", "临港", "嘉定", "松江", "徐汇", "南山", "虎门") if k in txt]
            res, tr = await self._execute_tool(
                db, user, "plan_my_multi_stop_route", {"station_names": st_kws}, cards, origin_lat=origin_lat, origin_lng=origin_lng
            )
            traces.append(tr)
            if res.get("stop_count", 0) == 0:
                return res["message"], traces, cards, "deterministic-copilot"
            lines = [
                f"已为你按「紧急/消缺优先 + 最短公路里程」完成多站串联路线规划（起点：{res['origin']}）：",
                f"总计 {res['stop_count']} 座站点，总驾车里程约 {res['total_road_km']} km，预计总耗时 {res['total_drive_minutes']} 分钟。",
                "",
            ]
            for leg in res["legs"]:
                lines.append(f"第 {leg['seq']} 站：{leg['station_name']}（{leg['reason']}）")
                lines.append(f"  ↳ {leg['route_summary']}")
            return "\n".join(lines), traces, cards, "deterministic-copilot"

        # 3. 模拟考核刷题
        if any(k in txt for k in ("考核", "刷题", "出题", "测试我", "考考我", "模拟考", "自测")):
            if is_admin and any(k in txt for k in ("全员", "大家", "通过率", "统计", "平均分")):
                res, tr = await self._execute_tool(db, user, "query_exam_overview", {}, cards)
                traces.append(tr)
                ans = (
                    f"全员知识库技能考核统计：累计下发 {res['paper_count']} 套试卷，共覆盖 {res['total_assigned']} 人次，"
                    f"已完成 {res['completed_count']} 人次，待作答 {res['pending_count']} 人次。"
                    + (f"当前平均分 {res['avg_score']} 分，通过率 {res['pass_rate_pct']}%。" if res["avg_score"] is not None else "目前尚无人交卷。")
                )
                return ans, traces, cards, "deterministic-copilot"
            res, tr = await self._execute_tool(db, user, "start_practice_quiz", {"topic": txt, "count": 3}, cards)
            traces.append(tr)
            return f"已为你从运维知识库现场抽取 {res['question_count']} 道模拟自测题（涵盖：{'、'.join(res['topics'])}），请直接在下方互动卡片作答，提交后立刻出分和解析！", traces, cards, "deterministic-copilot"

        # 4. 请假
        if any(k in txt for k in ("请假", "休假", "事假", "病假", "调休")):
            if any(k in txt for k in ("进度", "审批", "记录", "查")):
                res, tr = await self._execute_tool(db, user, "query_my_leave_status", {}, cards)
                traces.append(tr)
                if not res["items"]:
                    return "你目前暂无请假申请记录。如需请假，直接告诉我请假时间和事由即可。", traces, cards, "deterministic-copilot"
                top = res["items"][0]
                return f"你最近一条请假申请：{top['leave_type']}（{top['start_date']} 至 {top['end_date']}，事由：{top['reason']}），当前审批状态为「{top['status']}」。", traces, cards, "deterministic-copilot"
            ltype = "病假" if "病假" in txt else ("调休" if "调休" in txt else "事假")
            res, tr = await self._execute_tool(db, user, "prepare_leave_draft", {"leave_type": ltype, "reason": txt[:60]}, cards)
            traces.append(tr)
            return f"我已帮你整理好「{ltype}」申请草稿（{res['start_date']} 至 {res['end_date']}），请核对下方卡片内容并点击「确认提交请假」。", traces, cards, "deterministic-copilot"

        # 5. 业绩 / 排名
        if any(k in txt for k in ("业绩", "排名", "表现", "完成率", "绩效")):
            if is_admin and any(k in txt for k in ("全员", "大家", "团队", "最忙", "空闲", "12")):
                res, tr = await self._execute_tool(db, user, "query_team_workload_ranking", {}, cards)
                traces.append(tr)
                busy = "、".join(f"{r['name']}({r['pending_orders']}单)" for r in res["busiest_top3"])
                idle = "、".join(f"{r['name']}({r['pending_orders']}单)" for r in res["most_available_top3"])
                return f"当前 {res['team_size']} 名一线运维师傅负荷概览：\n• 手头最忙 Top3：{busy}\n• 当前最空闲可派单 Top3：{idle}\n• 休假中：{'、'.join(res['on_leave']) or '无'}", traces, cards, "deterministic-copilot"
            res, tr = await self._execute_tool(db, user, "query_my_performance", {}, cards)
            traces.append(tr)
            exam_str = f"，知识库考核平均 {res['exam_avg_score']} 分" if res["exam_avg_score"] is not None else (f"，还有 {res['exams_pending']} 套考核待完成" if res["exams_pending"] else "")
            return (
                f"{res['real_name']}，你的实时运维业绩如下：\n"
                f"1. 工单表现：累计 {res['total_orders']} 单，已完工 {res['completed_orders']} 单，在手待办 {res['pending_orders']} 单，完成率 {res['completion_rate_pct']}%（逾期 {res['overdue_orders']} 单）；\n"
                f"2. 团队排名：在 {res['team_size']} 名运维师傅中暂列第 {res['team_rank']} 名（团队平均完工 {res['team_avg_completed']} 单）；\n"
                f"3. 现场贡献：累计巡检留档 {res['inspection_records_count']} 次、上报故障 {res['faults_reported_count']} 起{exam_str}。"
            ), traces, cards, "deterministic-copilot"

        # 6. 管理员大盘/风险
        if is_admin and any(k in txt for k in ("全平台", "风险", "大盘", "危险", "逾期", "最忙", "空闲")):
            res, tr = await self._execute_tool(db, user, "query_platform_overview", {}, cards)
            traces.append(tr)
            res2, tr2 = await self._execute_tool(db, user, "get_weather_advisory", {"region": "上海市"}, cards)
            traces.append(tr2)
            return (
                f"全平台实时态势总结：\n"
                f"1. 工单态势：总工单 {res['total_orders']} 单，待派 {res['unassigned_orders']} 单，逾期 {res['overdue_count']} 单，已完工 {res['completed_orders']} 单；\n"
                f"2. 故障与消防：待核查故障 {res['pending_faults_count']} 起；灭火器缺失站点：{'、'.join(res['missing_extinguisher_stations']) or '无'}；\n"
                f"3. 实时气象（{res2['region']}）：{res2['condition']} {res2['temperature_c']}℃，{res2['alert']}。"
            ), traces, cards, "deterministic-copilot"

        # 7. 天气 / 电价 / 单站路线 / 我的工单 / 知识库
        if any(k in txt for k in ("天气", "气温", "下雨", "寒潮", "高温")):
            region = "深圳市" if "深圳" in txt else "上海市"
            res, tr = await self._execute_tool(db, user, "get_weather_advisory", {"region": region}, cards)
            traces.append(tr)
            return f"{res['region']}当前实时气象：{res['condition']}，气温 {res['temperature_c']}℃，湿度 {res['humidity_pct']}%，{res['wind_level']}。\n运维提示：{res['alert']}", traces, cards, "deterministic-copilot"

        if any(k in txt for k in ("电价", "峰谷", "套利", "尖峰")):
            region = "深圳市" if "深圳" in txt else "上海市"
            res, tr = await self._execute_tool(db, user, "get_power_market_tariff", {"region": region}, cards)
            traces.append(tr)
            return f"{res['tariff_province']}当前时段（{res['current_time_cn']}）属于「{res['current_tier']}」（{res['current_slot']}，{res['current_price']} 元/kWh）。\n运维策略：{res['current_strategy']}。", traces, cards, "deterministic-copilot"

        if any(k in txt for k in ("开车", "多久", "导航", "去")):
            kw = next((k for k in ("张江", "虹桥", "临港", "嘉定", "松江", "徐汇", "南山", "虎门") if k in txt), "张江")
            res, tr = await self._execute_tool(db, user, "plan_station_route", {"station_name": kw}, cards, origin_lat=origin_lat, origin_lng=origin_lng)
            traces.append(tr)
            return f"前往「{res.get('station_name')}」的实时驾车路线：{res.get('route_summary')}。可点击下方卡片直接拉起高德导航。", traces, cards, "deterministic-copilot"

        if any(k in txt for k in ("工单", "待办", "手头")):
            res, tr = await self._execute_tool(db, user, "query_my_work_orders", {}, cards)
            traces.append(tr)
            if not res["active_orders"]:
                return "你手头目前没有未完成的待办工单，状态很清爽！", traces, cards, "deterministic-copilot"
            lines = [f"你当前手头共有 {res['active_count']} 条待办工单："]
            for i, o in enumerate(res["active_orders"][:5], 1):
                lines.append(f"{i}. 【{o['order_type']}·{o['time_status']}】{o['order_name']}（{o['station_name']}，状态：{o['status']}）")
            return "\n".join(lines), traces, cards, "deterministic-copilot"

        # 默认走 RAG 知识库排障
        res, tr = await self._execute_tool(db, user, "rag_search_knowledge", {"query": txt}, cards)
        traces.append(tr)
        hits = res.get("hits") or []
        if hits:
            return f"参考知识库《{hits[0]['title']}》：\n{hits[0]['snippet']}\n\n你可以继续追问具体排查细节，或让我直接出 3 道题帮你自测掌握情况。", traces, cards, "deterministic-copilot"
        return "收到！你可以问我个人业绩排名、多单高德路线规划、实时天气电价、故障排查步骤，或让我帮你写工作汇报推送到飞书、做知识库模拟刷题。", traces, cards, "deterministic-copilot"

    @staticmethod
    def _needs_kb_grounding(text: str) -> bool:
        """Detect technical/SOP/safety/fault/price/EV-brand questions that MUST be grounded in RAG V3."""
        q = (text or "").strip()
        if len(q) < 4:
            return False
        # Skip pure greetings / smalltalk
        if q in ("你好", "您好", "嗨", "hello", "hi", "谢谢", "好的", "明白了", "收到"):
            return False
        pattern = re.compile(
            r"(?:dc-|pcs-|pv-|lc-|sp-|cem-|bem-|gb/t|nb/t|e\d{2,3}"
            r"|故障|报警|告警|排查|处置|维修|检修|消缺|过温|冒烟|黑烟|起火|灭火|撬门|消防|热失控|绝缘|接地|防雷|冷却液|液冷"
            r"|握手|通信|超时|跳闸|粘连|接触器|电子锁|拔不出|压差|谐波|热斑|枪头|充不了|没动静|不走字|变红"
            r"|工作票|安全|红线|巡检周期|子任务上限|围栏|重排|制度|规范|标准|sop|备件|库存|底价|采购|单价|套利|电价"
            r"|特斯拉|蔚来|比亚迪|宁德时代|理想|问界|nacs|换电站|麒麟电池|神行)",
            re.IGNORECASE,
        )
        return bool(pattern.search(q))

    def _build_follow_ups(self, user: CurrentUserContext, traces: list[dict[str, Any]]) -> list[str]:
        used = {t["tool"] for t in traces}
        if user.data_scope in ("platform", "project", "station"):
            if "query_platform_overview" in used:
                return ["12位师傅里谁最空闲可派单？", "查看全员技能考核通过率", "上海和深圳今天实时天气如何？"]
            if "query_team_workload_ranking" in used:
                return ["总结今天全平台最紧急的3个风险", "查看全员技能考核平均分"]
            return ["总结今天全平台最紧急的风险和逾期单", "谁现在最忙、谁最空闲？", "查看张江站健康状态与当前分时电价"]
        if "query_my_performance" in used:
            return ["帮我写一份正式周报并推到我飞书", "规划我手头所有工单的最优路线", "出3道知识库模拟考题测测我"]
        if "plan_my_multi_stop_route" in used:
            return ["今天上海适合户外巡检吗？", "查看我这个月业绩和排名"]
        if "prepare_feishu_work_report" in used:
            return ["把刚才的汇报改得更简短（3条要点）", "加上明天的防凝露特巡计划再改一版"]
        if "start_practice_quiz" in used:
            return ["再出3道液冷和BMS方面的模拟题", "查看我的历史考核成绩和业绩"]
        return ["我这个月业绩和排名怎么样？", "帮我规划手头工单的高德最优路线", "帮我写一份今天工作日报推到飞书", "出3道知识库模拟题考考我"]

    async def chat(
        self,
        db: AsyncSession,
        *,
        user: CurrentUserContext,
        message_text: str,
        session_id: Optional[str] = None,
        channel: str = "h5",
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
    ) -> dict[str, Any]:
        # 1. 加载或创建持久化多轮会话
        session: Optional[AIChatSession] = None
        if session_id:
            session = (
                await db.execute(select(AIChatSession).where(AIChatSession.id == session_id, AIChatSession.user_id == user.id))
            ).scalar_one_or_none()
        if not session:
            session = AIChatSession(
                user_id=user.id,
                title=message_text.strip()[:30] or "新对话",
                channel=channel,
            )
            db.add(session)
            await db.flush()

        # 加载当前会话历史消息并执行「滑动窗口 + 滚动摘要上下文压缩」
        all_prev_msgs = (
            await db.execute(
                select(AIChatMessage)
                .where(AIChatMessage.session_id == session.id)
                .order_by(AIChatMessage.created_at)
            )
        ).scalars().all()
        window_msgs, memory_summary, compressed_cnt, raw_overflow_chars = await self._compress_overflow_memory(
            session, list(all_prev_msgs)
        )

        # 存入本轮用户消息
        db.add(AIChatMessage(session_id=session.id, role="user", content=message_text.strip()))
        session.updated_at = datetime.utcnow()
        await db.flush()

        is_admin = user.data_scope in ("platform", "project", "station")
        role_desc = "平台调度管理员（拥有全平台大盘、12人团队调度与考核查看权限）" if is_admin else f"一线运维工程师「{user.real_name}」（仅可查询本人业绩/工单/请假、多站路线规划、公共知识库、实时天气电价与个人飞书汇报）"

        # 实时读取系统参数表中的最新周期巡检与预警规则（确保管理员在后台改完立即在 AI 助手中生效）
        param_rows = (await db.execute(select(SysParam))).scalars().all()
        pmap = {p.param_key: (p.param_value or {}) for p in param_rows}
        wo_r = pmap.get("work_order_rules", {})
        insp_r = pmap.get("inspection_rules", {})
        rem_r = pmap.get("reminder_rules", {})
        ai_sw = pmap.get("ai_switches", {})
        runtime_rules_block = (
            "\n\n【当前平台实时生效的系统参数配置（管理员在「系统与知识库 → 周期巡检与预警规则」最新保存值，若与静态制度文档不同，回答“当前平台配置/阈值/周期”时必须以此实时配置为准）】\n"
            f"- 默认周期巡检间隔：每 {int(wo_r.get('periodic_cycle_days', 15))} 天一次\n"
            f"- 每位师傅每日最多接单上限：{int(wo_r.get('max_daily_subtasks_per_staff', 6))} 单\n"
            f"- 现场 GPS 签到允许定位偏差：{int(insp_r.get('gps_max_distance_meters', 500))} 米\n"
            f"- 工单快到期提前提醒：{int(rem_r.get('due_soon_hours', 12))} 小时\n"
            f"- 高温特巡触发阈值：≥ {int(insp_r.get('high_temp_alert_c', 35))} ℃\n"
            f"- 寒潮特巡触发阈值：≤ {int(insp_r.get('low_temp_alert_c', 5))} ℃\n"
            f"- 高峰负荷特巡触发阈值：≥ {int(insp_r.get('peak_load_alert_pct', 85))}%\n"
            f"- 自动预警高温/高峰特巡开关：{'已开启' if ai_sw.get('auto_special_patrol_advisory', True) else '已关闭'}\n"
            f"- AI 派单需人工确认：{'必须确认' if ai_sw.get('require_human_confirmation', True) else '自动派发'}\n"
            f"- 巡检异常必须上传照片：{'必填' if insp_r.get('require_photo_on_abnormal', True) else '选填'}\n"
        )

        memory_block = (
            f"\n\n【历史对话上下文压缩摘要（已压缩前 {compressed_cnt} 条滑出窗口的早期消息，回答追问时请结合以下关键事实）】\n{memory_summary}\n"
            if (compressed_cnt > 0 and memory_summary)
            else ""
        )

        system_prompt = (
            f"你是充电桩运维管理 AI 平台的专属智能助手 Copilot。当前对话用户是：{role_desc}，今天日期：{date.today()}。\n"
            "工作原则（必须严格执行）：\n"
            "1. 【强制知识库查证】凡涉及设备故障码、现场异常（如冒烟、起火、异响、过温、绝缘报警、插枪无反应、跳闸、拔不出枪、压差等大白话描述）、消防安全操作、国标规范、备件规格/采购底价、巡检周期/审批制度，以及外部车企品牌（特斯拉/蔚来/比亚迪/宁德时代/理想/问界等）问题，**第一步必须先调用 rag_search_knowledge 检索企业知识库**，绝对禁止跳过查库直接用通用常识作答！若问题询问的是“当前系统设置的巡检周期/高温寒潮阈值/派单上限”，务必结合下方【当前平台实时生效的系统参数配置】准确回答最新生效值。\n"
            "2. 【严格忠实知识库与安全拒答】当 rag_search_knowledge 返回命中结果时，必须严格依据企业知识库父块原文里的具体措施、数值与红线（如灭火介质、阈值、备件编号、周期）分点作答，并在开头或结尾明确标注引用文档《标题》；当 rag_search_knowledge 返回 refusal_triggered=true（0 条命中）时，**必须直接安全拒答**，明确告知『本平台知识库暂未收录该资料（或当前账号无权限查看），为防止误导已触发安全拒答』，严禁编造步骤、协议参数或价格！\n"
            "3. 遇到需要查实时数据、个人业绩、手头工单、多站路线规划、天气、分时电价、请假、工作汇报、模拟考核的问题，同样必须优先调用对应工具获取真实结果，严禁编造数字。\n"
            "4. 如果用户想规划多站跑单路线（哪怕提到多个站点名或“规划手头几个单的路线”），务必调用 plan_my_multi_stop_route。\n"
            "5. 如果用户想生成工作汇报并推到飞书（日报/周报/月报/总结/任意风格），先调用 prepare_feishu_work_report 获取真实业绩，然后严格按用户指定的语气、字数、结构写出完整高质量的汇报正文（纯中文清晰分点，不要使用 Markdown 表格符号 | 或 ### 标题）。\n"
            "6. 如果用户在多轮对话里要求修改刚才生成的汇报（如“改简短一点/加明天计划”），直接基于上下文改写并再次调用 prepare_feishu_work_report 让前端刷新一键推送飞书卡片。\n"
            "7. 如果用户想刷题自测/模拟考核，调用 start_practice_quiz。\n"
            "8. 如果一线员工试图越权套取他人隐私或全平台敏感信息，礼貌说明权限边界。\n"
            "9. 回答风格自然亲切、条理清晰、禁止输出乱码或原始 JSON。"
            f"{runtime_rules_block}"
            f"{memory_block}"
        )

        llm_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for pm in window_msgs:
            llm_messages.append({"role": pm.role, "content": pm.content[: self.MAX_MSG_CHARS]})
        llm_messages.append({"role": "user", "content": message_text.strip()})

        # 1.5 本地 INT8 ONNX 三级漏斗路由（L0 精确规则 → L1 ONNX + 温度校准 → L2 门控 / RBAC 硬隔离）
        prev_user_ctx = ""
        for pm in reversed(window_msgs):
            if pm.role == "user" and (pm.content or "").strip():
                prev_user_ctx = re.sub(r"\s+", " ", pm.content.strip())[:48]
                break
        route_decision = charging_intent_router.classify(
            message_text,
            is_admin=is_admin,
            prev_context=prev_user_ctx,
        )

        tools_all = self._build_tool_schemas(user)
        if route_decision.allowed_tool_names is not None:
            tools = [t for t in tools_all if t.get("function", {}).get("name") in route_decision.allowed_tool_names]
            # 防御性保护：裁剪为空但非阻断/非寒暄时退回全量 RBAC 工具
            if not tools and not route_decision.rbac_blocked and not route_decision.fast_chitchat:
                tools = tools_all
        else:
            tools = tools_all

        tool_traces: list[dict[str, Any]] = []
        action_cards: list[dict[str, Any]] = []
        final_answer = ""
        model_used = "deterministic-copilot"

        # L0/L1 高置信快速通道：RBAC 越权拦截 / 纯寒暄秒回（<15ms，0 Token）
        if route_decision.rbac_blocked:
            final_answer = (
                f"抱歉，{user.real_name}，您当前是一线运维工程师权限，"
                "全平台大盘风险、12人团队忙闲排行与全员考核统计仅对调度管理员开放。"
                "如需查询您本人的业绩排名、在手工单、请假进度、跑单路线或故障排查规范，随时告诉我！"
            )
            model_used = f"intent-router:{route_decision.source}"
        elif route_decision.fast_chitchat:
            low_q = message_text.strip().lower()
            if any(w in low_q for w in ("谢", "感谢", "辛苦")):
                final_answer = "不客气！现场注意安全，有故障排查、路线规划或汇报需要随时叫我。"
            elif any(w in low_q for w in ("再见", "拜拜", "先去忙", "回头")):
                final_answer = "好的，路上和现场注意安全，有需要随时找我！"
            elif any(w in low_q for w in ("收到", "明白", "好的", "好滴", "了解", "嗯")):
                final_answer = "收到！还有其他要查的随时跟我说。"
            else:
                final_answer = (
                    f"你好，{user.real_name}！我是充电桩运维 Copilot。"
                    "你可以直接问我故障排查/消防规范、个人业绩与待办工单、多站高德路线、实时天气电价，或让我帮你写日报推飞书、出模拟考题。"
                )
            model_used = f"intent-router:{route_decision.source}"

        # 2. 原生 Function Calling ReAct 循环（最多 3 轮工具调用）
        first_try = None if final_answer else await llm_gateway.chat_with_tools(messages=llm_messages, tools=tools)
        if first_try is not None:
            model_used = first_try["model"]
            cur_resp = first_try

            # 强制 RAG V3 查证护栏：与本地 ONNX 路由器判定 `force_kb_grounding` 取并集，杜绝漏查知识库自由发挥！
            if not (cur_resp.get("tool_calls") or []) and (
                route_decision.force_kb_grounding or self._needs_kb_grounding(message_text)
            ):
                t_res, trace = await self._execute_tool(
                    db,
                    user,
                    "rag_search_knowledge",
                    {"query": message_text.strip()},
                    action_cards,
                    origin_lat=origin_lat,
                    origin_lng=origin_lng,
                )
                tool_traces.append(trace)
                synth_call_id = "call_rag_v3_guard"
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": synth_call_id,
                                "type": "function",
                                "function": {
                                    "name": "rag_search_knowledge",
                                    "arguments": json.dumps({"query": message_text.strip()}, ensure_ascii=False),
                                },
                            }
                        ],
                    }
                )
                llm_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": synth_call_id,
                        "content": json.dumps(t_res, ensure_ascii=False)[:3500],
                    }
                )
                grounded_resp = await llm_gateway.chat_with_tools(messages=llm_messages, tools=[])
                if grounded_resp and grounded_resp.get("content"):
                    cur_resp = grounded_resp
                    model_used = grounded_resp["model"]

            for _step in range(3):
                tcalls = cur_resp.get("tool_calls") or []
                if not tcalls:
                    final_answer = cur_resp.get("content") or ""
                    break

                # 追加 assistant 的 tool_calls 消息
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": cur_resp.get("content") or "",
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": tc["arguments"]},
                            }
                            for tc in tcalls
                        ],
                    }
                )
                for tc in tcalls:
                    try:
                        parsed_args = json.loads(tc["arguments"]) if isinstance(tc["arguments"], str) else (tc["arguments"] or {})
                    except Exception:
                        parsed_args = {}
                    t_res, trace = await self._execute_tool(
                        db,
                        user,
                        tc["name"],
                        parsed_args,
                        action_cards,
                        origin_lat=origin_lat,
                        origin_lng=origin_lng,
                    )
                    tool_traces.append(trace)
                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(t_res, ensure_ascii=False)[:3500],
                        }
                    )

                next_resp = await llm_gateway.chat_with_tools(messages=llm_messages, tools=tools)
                if next_resp is None:
                    break
                model_used = next_resp["model"]
                cur_resp = next_resp
            else:
                # 若第 3 轮后仍未出纯文本，再请求一次最终总结
                summary_resp = await llm_gateway.chat_with_tools(messages=llm_messages, tools=[])
                if summary_resp:
                    final_answer = summary_resp.get("content") or ""

        # 若在线 LLM 未启用或未返回文本，平滑切入确定性多工具引擎
        if not final_answer:
            final_answer, fb_traces, fb_cards, model_used = await self._deterministic_fallback_chat(
                db, user, message_text, origin_lat=origin_lat, origin_lng=origin_lng
            )
            if not tool_traces:
                tool_traces = fb_traces
            if not action_cards:
                action_cards = fb_cards

        final_answer = clean_plain_text(final_answer, max_len=1600)

        # 若生成了飞书工作汇报卡片，将最终润色好的汇报正文填入卡片 payload
        for c in action_cards:
            if c.get("type") == "push_feishu_report" and not c.get("report_content"):
                c["report_content"] = final_answer

        follow_ups = self._build_follow_ups(user, tool_traces)

        ai_msg = AIChatMessage(
            session_id=session.id,
            role="assistant",
            content=final_answer,
            tool_traces=tool_traces,
            action_cards=action_cards,
            follow_ups=follow_ups,
            model_used=model_used,
        )
        db.add(ai_msg)
        await db.commit()

        total_after = len(all_prev_msgs) + 2
        memory_state = self.build_memory_state(
            total_messages=total_after,
            compressed_messages=compressed_cnt,
            memory_summary=memory_summary,
            raw_overflow_chars=raw_overflow_chars,
        )

        return {
            "session_id": session.id,
            "session_title": session.title,
            "message_id": ai_msg.id,
            "answer": final_answer,
            "tool_traces": tool_traces,
            "action_cards": action_cards,
            "follow_ups": follow_ups,
            "model_used": model_used,
            "memory_state": memory_state,
            "router_decision": route_decision.to_dict(),
        }

    async def chat_stream(
        self,
        db: AsyncSession,
        *,
        user: CurrentUserContext,
        message_text: str,
        session_id: Optional[str] = None,
        channel: str = "h5",
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """标准 SSE 流式多轮 Copilot：路由毫秒推送 -> 工具阶段事件 -> 真 Token 逐字输出 -> 落库收口。"""
        # 1. 加载或创建持久化多轮会话
        session: Optional[AIChatSession] = None
        if session_id:
            session = (
                await db.execute(select(AIChatSession).where(AIChatSession.id == session_id, AIChatSession.user_id == user.id))
            ).scalar_one_or_none()
        if not session:
            session = AIChatSession(
                user_id=user.id,
                title=message_text.strip()[:30] or "新对话",
                channel=channel,
            )
            db.add(session)
            await db.flush()

        all_prev_msgs = (
            await db.execute(
                select(AIChatMessage)
                .where(AIChatMessage.session_id == session.id)
                .order_by(AIChatMessage.created_at)
            )
        ).scalars().all()
        window_msgs, memory_summary, compressed_cnt, raw_overflow_chars = await self._compress_overflow_memory(
            session, list(all_prev_msgs)
        )

        db.add(AIChatMessage(session_id=session.id, role="user", content=message_text.strip()))
        session.updated_at = datetime.utcnow()
        await db.flush()

        is_admin = user.data_scope in ("platform", "project", "station")

        # 1.5 本地 INT8 ONNX 三级漏斗路由 -> 第一时间推给前端渲染彩色徽章
        prev_user_ctx = ""
        for pm in reversed(window_msgs):
            if pm.role == "user" and (pm.content or "").strip():
                prev_user_ctx = re.sub(r"\s+", " ", pm.content.strip())[:48]
                break
        route_decision = charging_intent_router.classify(
            message_text,
            is_admin=is_admin,
            prev_context=prev_user_ctx,
        )
        yield {"event": "router", "data": route_decision.to_dict()}

        async def _emit_chunks(text: str, step: int = 4, delay: float = 0.012):
            for i in range(0, len(text), step):
                yield {"event": "token", "data": {"delta": text[i : i + step]}}
                if delay > 0:
                    await asyncio.sleep(delay)

        tool_traces: list[dict[str, Any]] = []
        action_cards: list[dict[str, Any]] = []
        final_answer = ""
        model_used = "deterministic-copilot"

        # 快速通道：RBAC 越权拦截 / 纯寒暄秒回（0 Token，不调大模型）
        if route_decision.rbac_blocked:
            final_answer = (
                f"抱歉，{user.real_name}，您当前是一线运维工程师权限，"
                "全平台大盘风险、12人团队忙闲排行与全员考核统计仅对调度管理员开放。"
                "如需查询您本人的业绩排名、在手工单、请假进度、跑单路线或故障排查规范，随时告诉我！"
            )
            model_used = f"intent-router:{route_decision.source}"
            async for ev in _emit_chunks(final_answer, step=5, delay=0.01):
                yield ev
        elif route_decision.fast_chitchat:
            low_q = message_text.strip().lower()
            if any(w in low_q for w in ("谢", "感谢", "辛苦")):
                final_answer = "不客气！现场注意安全，有故障排查、路线规划或汇报需要随时叫我。"
            elif any(w in low_q for w in ("再见", "拜拜", "先去忙", "回头")):
                final_answer = "好的，路上和现场注意安全，有需要随时找我！"
            elif any(w in low_q for w in ("收到", "明白", "好的", "好滴", "了解", "嗯")):
                final_answer = "收到！还有其他要查的随时跟我说。"
            else:
                final_answer = (
                    f"你好，{user.real_name}！我是充电桩运维 Copilot。"
                    "你可以直接问我故障排查/消防规范、个人业绩与待办工单、多站高德路线、实时天气电价，或让我帮你写日报推飞书、出模拟考题。"
                )
            model_used = f"intent-router:{route_decision.source}"
            async for ev in _emit_chunks(final_answer, step=5, delay=0.01):
                yield ev
        else:
            role_desc = (
                "平台调度管理员（拥有全平台大盘、12人团队调度与考核查看权限）"
                if is_admin
                else f"一线运维工程师「{user.real_name}」（仅可查询本人业绩/工单/请假、多站路线规划、公共知识库、实时天气电价与个人飞书汇报）"
            )
            param_rows = (await db.execute(select(SysParam))).scalars().all()
            pmap = {p.param_key: (p.param_value or {}) for p in param_rows}
            wo_r = pmap.get("work_order_rules", {})
            insp_r = pmap.get("inspection_rules", {})
            rem_r = pmap.get("reminder_rules", {})
            ai_sw = pmap.get("ai_switches", {})
            runtime_rules_block = (
                "\n\n【当前平台实时生效的系统参数配置】\n"
                f"- 默认周期巡检间隔：每 {int(wo_r.get('periodic_cycle_days', 15))} 天一次\n"
                f"- 每位师傅每日最多接单上限：{int(wo_r.get('max_daily_subtasks_per_staff', 6))} 单\n"
                f"- 现场 GPS 签到允许定位偏差：{int(insp_r.get('gps_max_distance_meters', 500))} 米\n"
                f"- 工单快到期提前提醒：{int(rem_r.get('due_soon_hours', 12))} 小时\n"
                f"- 高温特巡触发阈值：≥ {int(insp_r.get('high_temp_alert_c', 35))} ℃\n"
                f"- 寒潮特巡触发阈值：≤ {int(insp_r.get('low_temp_alert_c', 5))} ℃\n"
                f"- 高峰负荷特巡触发阈值：≥ {int(insp_r.get('peak_load_alert_pct', 85))}%\n"
                f"- 自动预警高温/高峰特巡开关：{'已开启' if ai_sw.get('auto_special_patrol_advisory', True) else '已关闭'}\n"
                f"- AI 派单需人工确认：{'必须确认' if ai_sw.get('require_human_confirmation', True) else '自动派发'}\n"
                f"- 巡检异常必须上传照片：{'必填' if insp_r.get('require_photo_on_abnormal', True) else '选填'}\n"
            )
            memory_block = (
                f"\n\n【历史对话上下文压缩摘要（已压缩前 {compressed_cnt} 条早期消息）】\n{memory_summary}\n"
                if (compressed_cnt > 0 and memory_summary)
                else ""
            )
            system_prompt = (
                f"你是充电桩运维管理 AI 平台的专属智能助手 Copilot。当前对话用户是：{role_desc}，今天日期：{date.today()}。\n"
                "工作原则：\n"
                "1. 凡涉及设备故障码、现场异常、消防安全红线、国标规范、备件规格/采购底价、巡检周期/制度或外部车企问题，第一步必须先调用 rag_search_knowledge 检索知识库。\n"
                "2. 严格依据知识库原文与实时配置回答并标注《标题》；若 refusal_triggered=true 必须直接安全拒答，严禁编造。\n"
                "3. 实时数据、个人业绩、手头工单、多站路线、天气电价、请假、工作汇报、模拟考核均须先调用对应工具。\n"
                "4. 纯中文清晰分点，不要使用 Markdown 表格符号 | 或 ### 标题。"
                f"{runtime_rules_block}"
                f"{memory_block}"
            )
            llm_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
            for pm in window_msgs:
                llm_messages.append({"role": pm.role, "content": pm.content[: self.MAX_MSG_CHARS]})
            llm_messages.append({"role": "user", "content": message_text.strip()})

            tools_all = self._build_tool_schemas(user)
            if route_decision.allowed_tool_names is not None:
                tools = [t for t in tools_all if t.get("function", {}).get("name") in route_decision.allowed_tool_names]
                if not tools:
                    tools = tools_all
            else:
                tools = tools_all

            # 若命中强制 RAG 查证护栏，先直接查库并推 tool_start / tool_done，再流式作答（避免首轮干等 LLM 才决定调 RAG！）
            rag_pre_called = False
            if route_decision.force_kb_grounding or self._needs_kb_grounding(message_text):
                rag_pre_called = True
                yield {"event": "tool_start", "data": {"tool": "rag_search_knowledge", "label": TOOL_LABELS.get("rag_search_knowledge", "RAG 知识库检索")}}
                prev_card_n = len(action_cards)
                t_res, trace = await self._execute_tool(
                    db,
                    user,
                    "rag_search_knowledge",
                    {"query": message_text.strip()},
                    action_cards,
                    origin_lat=origin_lat,
                    origin_lng=origin_lng,
                )
                tool_traces.append(trace)
                new_cards = action_cards[prev_card_n:]
                yield {"event": "tool_done", "data": {"trace": trace, "new_cards": new_cards}}
                synth_call_id = "call_rag_v3_stream_pre"
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": synth_call_id,
                                "type": "function",
                                "function": {
                                    "name": "rag_search_knowledge",
                                    "arguments": json.dumps({"query": message_text.strip()}, ensure_ascii=False),
                                },
                            }
                        ],
                    }
                )
                llm_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": synth_call_id,
                        "content": json.dumps(t_res, ensure_ascii=False)[:3500],
                    }
                )

            yield {"event": "status", "data": {"text": "正在思考并流式生成..."}}

            stream_unavailable = False
            max_rounds = 1 if rag_pre_called and len(tools) == 1 else 3
            for round_idx in range(max_rounds):
                round_tools = [] if (rag_pre_called and len(tools) == 1) else tools
                final_ev: Optional[dict[str, Any]] = None
                streamed_text = ""
                async for sev in llm_gateway.stream_chat_with_tools(messages=llm_messages, tools=round_tools):
                    stype = sev.get("type")
                    if stype == "token":
                        delta = sev.get("delta") or ""
                        streamed_text += delta
                        model_used = sev.get("model", model_used)
                        yield {"event": "token", "data": {"delta": delta}}
                    elif stype == "final":
                        final_ev = sev
                        model_used = sev.get("model", model_used)
                    elif stype == "unavailable":
                        stream_unavailable = True

                if stream_unavailable or final_ev is None:
                    break

                tcalls = final_ev.get("tool_calls") or []
                if not tcalls:
                    final_answer = final_ev.get("content") or streamed_text
                    break

                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": final_ev.get("content") or "",
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": tc["arguments"]},
                            }
                            for tc in tcalls
                        ],
                    }
                )
                for tc in tcalls:
                    tname = tc["name"]
                    yield {"event": "tool_start", "data": {"tool": tname, "label": TOOL_LABELS.get(tname, tname)}}
                    try:
                        parsed_args = json.loads(tc["arguments"]) if isinstance(tc["arguments"], str) else (tc["arguments"] or {})
                    except Exception:
                        parsed_args = {}
                    prev_cn = len(action_cards)
                    t_res, trace = await self._execute_tool(
                        db,
                        user,
                        tname,
                        parsed_args,
                        action_cards,
                        origin_lat=origin_lat,
                        origin_lng=origin_lng,
                    )
                    tool_traces.append(trace)
                    yield {"event": "tool_done", "data": {"trace": trace, "new_cards": action_cards[prev_cn:]}}
                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(t_res, ensure_ascii=False)[:3500],
                        }
                    )
                if round_idx == max_rounds - 1:
                    # 最终总结轮：强制关闭 tools 纯流式输出
                    yield {"event": "status", "data": {"text": "工具调用完毕，正在汇总输出..."}}
                    sum_text = ""
                    async for sev in llm_gateway.stream_chat_with_tools(messages=llm_messages, tools=[]):
                        if sev.get("type") == "token":
                            d = sev.get("delta") or ""
                            sum_text += d
                            yield {"event": "token", "data": {"delta": d}}
                        elif sev.get("type") == "final":
                            final_answer = sev.get("content") or sum_text
                            model_used = sev.get("model", model_used)

            # 在线 LLM 不可用时无缝切入确定性多工具兜底并做微流式输出
            if not final_answer:
                fb_answer, fb_traces, fb_cards, fb_model = await self._deterministic_fallback_chat(
                    db, user, message_text, origin_lat=origin_lat, origin_lng=origin_lng
                )
                final_answer = fb_answer
                model_used = fb_model
                if not tool_traces:
                    tool_traces = fb_traces
                    for tr in fb_traces:
                        yield {"event": "tool_done", "data": {"trace": tr, "new_cards": []}}
                if not action_cards:
                    action_cards = fb_cards
                    if fb_cards:
                        yield {"event": "cards", "data": {"action_cards": fb_cards}}
                async for ev in _emit_chunks(final_answer, step=5, delay=0.012):
                    yield ev

        final_answer = clean_plain_text(final_answer, max_len=1600)
        for c in action_cards:
            if c.get("type") == "push_feishu_report" and not c.get("report_content"):
                c["report_content"] = final_answer

        follow_ups = self._build_follow_ups(user, tool_traces)
        ai_msg = AIChatMessage(
            session_id=session.id,
            role="assistant",
            content=final_answer,
            tool_traces=tool_traces,
            action_cards=action_cards,
            follow_ups=follow_ups,
            model_used=model_used,
        )
        db.add(ai_msg)
        await db.commit()

        total_after = len(all_prev_msgs) + 2
        memory_state = self.build_memory_state(
            total_messages=total_after,
            compressed_messages=compressed_cnt,
            memory_summary=memory_summary,
            raw_overflow_chars=raw_overflow_chars,
        )
        yield {
            "event": "done",
            "data": {
                "session_id": session.id,
                "session_title": session.title,
                "message_id": ai_msg.id,
                "answer": final_answer,
                "tool_traces": tool_traces,
                "action_cards": action_cards,
                "follow_ups": follow_ups,
                "model_used": model_used,
                "memory_state": memory_state,
                "router_decision": route_decision.to_dict(),
            },
        }


copilot_agent = OpsCopilotAgent()
