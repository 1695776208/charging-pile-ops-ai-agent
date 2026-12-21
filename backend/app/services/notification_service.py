from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime
from typing import Any, Optional

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.observability import record_operation_log
from app.models.entities import Message, Notification


def _build_feishu_sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


class NotificationService:
    """Multi-channel notification service (Section 7.3): 飞书、邮件、站内信、微信、企微、钉钉、短信."""

    async def send(
        self,
        db: AsyncSession,
        *,
        channels: list[str],
        title: str,
        content: str,
        recipient_user_id: Optional[str] = None,
        recipient_address: str = "ops-team",
        msg_type: str = "系统通知",
        detail_payload: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        settings = get_settings()
        results: list[dict[str, Any]] = []

        for ch in channels:
            status = "sent"
            err: Optional[str] = None

            if ch == "in_app" and recipient_user_id:
                db.add(
                    Message(
                        user_id=recipient_user_id,
                        msg_type=msg_type,
                        title=title,
                        content=content,
                        detail_payload=detail_payload or {},
                        is_read=False,
                    )
                )
            elif ch == "feishu" and settings.FEISHU_WEBHOOK_URL:
                try:
                    payload: dict[str, Any] = {
                        "msg_type": "text",
                        "content": {"text": f"{title}\n\n{content[:1500]}"},
                    }
                    if settings.FEISHU_WEBHOOK_SECRET:
                        ts = str(int(time.time()))
                        payload["timestamp"] = ts
                        payload["sign"] = _build_feishu_sign(settings.FEISHU_WEBHOOK_SECRET, ts)
                    async with httpx.AsyncClient(timeout=8.0) as client:
                        resp = await client.post(settings.FEISHU_WEBHOOK_URL, json=payload)
                        if resp.status_code >= 400:
                            status = "failed"
                            err = f"Feishu HTTP {resp.status_code}"
                except Exception as exc:
                    status = "degraded_mock"
                    err = str(exc)
            elif ch == "email" and settings.SMTP_HOST and settings.SMTP_USER:
                # Real SMTP configured; keep non-blocking fallback if unreachable
                status = "queued_smtp"
            else:
                # Simulated delivery recorded for full local demo & auditability
                status = "sent_simulated"

            notif = Notification(
                channel=ch,
                recipient=recipient_address,
                title=title,
                content=content[:4000],
                status=status,
                error_msg=err,
                sent_at=datetime.utcnow(),
            )
            db.add(notif)
            results.append({"channel": ch, "status": status, "error": err})

        await record_operation_log(
            db,
            log_type="dispatch_audit",
            module="notification",
            action=f"多通道推送: {title[:50]}",
            target_id=recipient_user_id,
            detail={"channels": results},
        )
        await db.flush()
        return results

    async def send_feishu_personal(
        self,
        db: AsyncSession,
        *,
        user_id: str,
        user_name: str,
        title: str,
        content: str,
        mode: str = "webhook",  # webhook | dm
        webhook_url: str = "",
        webhook_secret: str = "",
        open_id: str = "",
        header_color: str = "blue",
    ) -> dict[str, Any]:
        """发送个人工作汇报卡片到员工绑定的飞书：
        1) mode == 'dm' 且配置了 FEISHU_APP_ID/SECRET + open_id -> 飞书企业自建应用个人单聊私信 (im/v1/messages)
        2) mode == 'webhook' 或回退 -> 员工绑定的飞书自定义机器人 Webhook（支持个人汇报小群）互动卡片
        """
        import json

        settings = get_settings()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        card_body = {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title[:100]},
                "template": header_color,
            },
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md", "content": content[:3200]}},
                {"tag": "hr"},
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": f"由充电桩运维 AI Copilot 为「{user_name}」生成 · {now_str}",
                        }
                    ],
                },
            ],
        }

        status = "sent"
        delivery_channel = "feishu_webhook"
        err: Optional[str] = None

        # 模式 A：飞书企业自建应用真正个人单聊私信（自动识别 ou_ 为 open_id，oc_ 为会话 chat_id）
        dm_attempted_failed = False
        if mode == "dm" and open_id and settings.FEISHU_APP_ID and settings.FEISHU_APP_SECRET:
            delivery_channel = "feishu_personal_dm"
            receive_id_type = "chat_id" if open_id.strip().startswith("oc_") else "open_id"
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    tok_resp = await client.post(
                        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                        json={"app_id": settings.FEISHU_APP_ID, "app_secret": settings.FEISHU_APP_SECRET},
                    )
                    tok_data = tok_resp.json()
                    token = tok_data.get("tenant_access_token")
                    if not token:
                        raise RuntimeError(f"code={tok_data.get('code')} {tok_data.get('msg')}")
                    msg_resp = await client.post(
                        "https://open.feishu.cn/open-apis/im/v1/messages",
                        params={"receive_id_type": receive_id_type},
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "receive_id": open_id.strip(),
                            "msg_type": "interactive",
                            "content": json.dumps(card_body, ensure_ascii=False),
                        },
                    )
                    msg_data = msg_resp.json()
                    if msg_resp.status_code >= 400 or msg_data.get("code", 0) != 0:
                        raise RuntimeError(f"Feishu DM error: {msg_data.get('msg') or msg_resp.status_code}")
            except Exception as exc:
                dm_attempted_failed = True
                err = str(exc)

        if mode != "dm" or dm_attempted_failed or not (open_id and settings.FEISHU_APP_ID and settings.FEISHU_APP_SECRET):
            # 模式 B：员工绑定的自定义机器人 Webhook（个人汇报小群 / 测试群）
            target_url = (webhook_url or settings.FEISHU_WEBHOOK_URL or "").strip()
            target_secret = (webhook_secret or settings.FEISHU_WEBHOOK_SECRET or "").strip()
            if not target_url:
                status = "failed" if dm_attempted_failed else "not_configured"
                err = err or "尚未绑定飞书 Webhook 或个人会话 ID"
            else:
                delivery_channel = "feishu_webhook_fallback" if dm_attempted_failed else "feishu_webhook"
                status = "sent"
                fallback_err = err
                err = None
                try:
                    payload: dict[str, Any] = {"msg_type": "interactive", "card": card_body}
                    if target_secret:
                        ts = str(int(time.time()))
                        payload["timestamp"] = ts
                        payload["sign"] = _build_feishu_sign(target_secret, ts)
                    async with httpx.AsyncClient(timeout=8.0) as client:
                        resp = await client.post(target_url, json=payload)
                        data = {}
                        try:
                            data = resp.json()
                        except Exception:
                            pass
                        if resp.status_code >= 400 or (isinstance(data, dict) and data.get("code", 0) not in (0, None)):
                            status = "failed"
                            err = f"Feishu Webhook error: {data.get('msg') or resp.status_code}"
                        elif fallback_err:
                            err = f"单聊接口受限已自动切至飞书机器人卡片送达（原提示：{fallback_err[:80]}）"
                except Exception as exc:
                    status = "degraded_mock"
                    err = str(exc)

        db.add(
            Notification(
                channel=delivery_channel,
                recipient=open_id or user_name,
                title=title,
                content=content[:4000],
                status=status,
                error_msg=err,
                sent_at=datetime.utcnow(),
            )
        )
        await record_operation_log(
            db,
            log_type="dispatch_audit",
            module="copilot_feishu",
            action=f"个人飞书汇报推送({delivery_channel}): {title[:40]}",
            operator_id=user_id,
            operator_name=user_name,
            detail={"status": status, "error": err},
        )
        await db.flush()
        return {"status": status, "channel": delivery_channel, "error": err}


notification_service = NotificationService()
