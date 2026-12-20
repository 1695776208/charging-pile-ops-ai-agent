from __future__ import annotations

import os
import time
from collections import defaultdict
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings


class MetricsRegistry:
    """Prometheus-compatible metrics registry covering Section 8.2 & 8.3 KPIs."""

    def __init__(self) -> None:
        self.start_time = time.time()
        self.http_requests_total: dict[tuple[str, str, int], int] = defaultdict(int)
        self.http_request_duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self.http_request_duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self.agent_node_duration_sum: dict[str, float] = defaultdict(float)
        self.agent_node_duration_count: dict[str, int] = defaultdict(int)
        self.agent_events_total: dict[str, int] = defaultdict(int)
        self.alerts_triggered: list[dict[str, Any]] = []

    def record_http(self, method: str, path: str, status_code: int, duration_s: float) -> None:
        norm_path = path.split("?")[0]
        self.http_requests_total[(method, norm_path, status_code)] += 1
        self.http_request_duration_sum[(method, norm_path)] += duration_s
        self.http_request_duration_count[(method, norm_path)] += 1

    def record_agent_node(self, node_name: str, duration_s: float) -> None:
        self.agent_node_duration_sum[node_name] += duration_s
        self.agent_node_duration_count[node_name] += 1

    def inc_agent_event(self, event_name: str, amount: int = 1) -> None:
        self.agent_events_total[event_name] += amount

    def push_alert(self, alert_type: str, severity: str, message: str, meta: Optional[dict] = None) -> None:
        self.alerts_triggered.append(
            {
                "alert_type": alert_type,
                "severity": severity,
                "message": message,
                "meta": meta or {},
                "timestamp": time.time(),
            }
        )
        if len(self.alerts_triggered) > 200:
            self.alerts_triggered = self.alerts_triggered[-200:]

    def render_prometheus(self) -> str:
        lines: list[str] = [
            "# HELP charging_ops_uptime_seconds Application uptime in seconds",
            "# TYPE charging_ops_uptime_seconds gauge",
            f"charging_ops_uptime_seconds {time.time() - self.start_time:.2f}",
            "# HELP charging_ops_http_requests_total Total HTTP requests",
            "# TYPE charging_ops_http_requests_total counter",
        ]
        for (method, path, code), val in sorted(self.http_requests_total.items()):
            safe_path = path.replace('"', '\\"')
            lines.append(
                f'charging_ops_http_requests_total{{method="{method}",path="{safe_path}",status="{code}"}} {val}'
            )

        lines.extend(
            [
                "# HELP charging_ops_http_request_duration_seconds_sum Total HTTP latency seconds",
                "# TYPE charging_ops_http_request_duration_seconds_sum counter",
            ]
        )
        for (method, path), val in sorted(self.http_request_duration_sum.items()):
            safe_path = path.replace('"', '\\"')
            lines.append(
                f'charging_ops_http_request_duration_seconds_sum{{method="{method}",path="{safe_path}"}} {val:.6f}'
            )

        lines.extend(
            [
                "# HELP charging_ops_agent_node_duration_seconds_avg Average LangGraph node duration",
                "# TYPE charging_ops_agent_node_duration_seconds_avg gauge",
            ]
        )
        for node, total_dur in sorted(self.agent_node_duration_sum.items()):
            cnt = max(self.agent_node_duration_count[node], 1)
            lines.append(f'charging_ops_agent_node_duration_seconds_avg{{node="{node}"}} {total_dur / cnt:.6f}')

        lines.extend(
            [
                "# HELP charging_ops_agent_events_total AI Agent business event counters",
                "# TYPE charging_ops_agent_events_total counter",
            ]
        )
        for evt, val in sorted(self.agent_events_total.items()):
            lines.append(f'charging_ops_agent_events_total{{event="{evt}"}} {val}')

        return "\n".join(lines) + "\n"

    def snapshot(self) -> dict[str, Any]:
        total_req = sum(self.http_requests_total.values())
        error_req = sum(v for (_, _, code), v in self.http_requests_total.items() if code >= 500)
        avg_nodes = {
            node: round(self.agent_node_duration_sum[node] / max(self.agent_node_duration_count[node], 1), 4)
            for node in self.agent_node_duration_sum
        }
        return {
            "uptime_seconds": round(time.time() - self.start_time, 1),
            "http_requests_total": total_req,
            "http_error_rate": round(error_req / total_req, 4) if total_req else 0.0,
            "agent_node_avg_seconds": avg_nodes,
            "agent_events": dict(self.agent_events_total),
            "recent_alerts": self.alerts_triggered[-20:],
        }


metrics_registry = MetricsRegistry()


def configure_tracing() -> None:
    """Apply LangSmith / Langfuse tracing env variables per Section 8.1."""
    settings = get_settings()
    if settings.LANGCHAIN_TRACING_V2 and settings.LANGCHAIN_API_KEY:
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = settings.LANGCHAIN_API_KEY
        os.environ["LANGCHAIN_PROJECT"] = settings.LANGCHAIN_PROJECT


async def record_operation_log(
    db: AsyncSession,
    *,
    log_type: str,
    module: str,
    action: str,
    operator_id: Optional[str] = None,
    operator_name: Optional[str] = None,
    target_id: Optional[str] = None,
    detail: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
    status: str = "success",
) -> None:
    """Persist structured audit logs: operation / login / rule_change / plan_audit / dispatch_audit / ai_audit."""
    from app.models.entities import OperationLog

    log = OperationLog(
        log_type=log_type,
        module=module,
        action=action,
        operator_id=operator_id,
        operator_name=operator_name or "system",
        target_id=target_id,
        detail=detail or {},
        ip_address=ip_address or "127.0.0.1",
        status=status,
    )
    db.add(log)
    await db.flush()
