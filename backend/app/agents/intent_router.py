"""本地 INT8 ONNX 轻量意图路由器（三级漏斗：L0 确定性规则 → L1 INT8 ONNX + 温度校准 → L2 门控与 RBAC 硬隔离）。

设计原则：
1. 零 PyTorch 推理依赖：仅用 onnxruntime + tokenizers + numpy 在 CPU 上运行（~24MB 模型，~5-15ms 延迟）。
2. 绝对安全兜底：缺失模型文件或推理依赖、或异常超时时自动回落 `rule_fallback`，绝不阻塞主对话流程。
3. RBAC 硬隔离：一线员工（non-admin）的允许工具集永不包含管理端工具；高置信越权请求直接拦截省 Token。
4. 支持多轮指代：接收 `prev_context`，自动拼接 `[上轮:xxx] 当前问句` 喂给微调分类器。
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.core.config import BASE_DIR, get_settings

logger = logging.getLogger(__name__)

try:
    import onnxruntime as ort
    from tokenizers import Tokenizer

    _ORT_AVAILABLE = True
except Exception:  # pragma: no cover - 可选推理依赖降级
    ort = None  # type: ignore[assignment]
    Tokenizer = None  # type: ignore[assignment]
    _ORT_AVAILABLE = False

# 工具域 → 精确工具名集合（对齐 OpsCopilotAgent._build_tool_schemas）
DOMAIN_TOOLS: dict[str, set[str]] = {
    "kb_troubleshoot": {"rag_search_knowledge"},
    "personal_ops": {
        "query_my_performance",
        "query_my_work_orders",
        "prepare_leave_draft",
        "query_my_leave_status",
    },
    "route_and_env": {
        "plan_station_route",
        "plan_my_multi_stop_route",
        "get_weather_advisory",
        "get_power_market_tariff",
        "get_station_equipment_health",
        "get_energy_storage_realtime",
    },
    "report_and_quiz": {
        "prepare_feishu_work_report",
        "start_practice_quiz",
    },
    "admin_analytics": {
        "query_platform_overview",
        "query_team_workload_ranking",
        "query_exam_overview",
    },
}

_ADMIN_ONLY_TOOLS = set(DOMAIN_TOOLS["admin_analytics"])

_CHITCHAT_EXACT = {
    "你好", "您好", "嗨", "哈喽", "hello", "hi", "hey", "谢谢", "多谢", "感谢",
    "辛苦了", "收到", "好的", "好滴", "明白了", "了解", "嗯嗯", "在吗", "在不在",
    "拜拜", "再见", "早安", "早上好", "中午好", "下午好", "晚上好",
}
_EXACT_CODE_RE = re.compile(r"\b(?:dc|pcs|pv|lc|sp|cem|bem)-[a-z0-9]+\b", re.IGNORECASE)
_MULTI_HINT_RE = re.compile(r"(?:顺便|同时|以及|顺路|还要|再帮我|然后再|一并|并且)")


def _softmax_np(logits: np.ndarray) -> np.ndarray:
    z = logits - logits.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


@dataclass
class RouteDecision:
    domain: str
    confidence: float
    source: str  # l0_rule | l1_onnx | l2_escalated | rule_fallback
    latency_ms: float
    escalate_to_full_react: bool = False
    rbac_blocked: bool = False
    fast_chitchat: bool = False
    force_kb_grounding: bool = False
    allowed_tool_names: Optional[set[str]] = None  # None 表示放行全量 RBAC 工具
    top2: list[dict[str, Any]] = field(default_factory=list)
    model_file: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "confidence": round(self.confidence, 4),
            "source": self.source,
            "latency_ms": round(self.latency_ms, 2),
            "escalate_to_full_react": self.escalate_to_full_react,
            "rbac_blocked": self.rbac_blocked,
            "fast_chitchat": self.fast_chitchat,
            "force_kb_grounding": self.force_kb_grounding,
            "allowed_tools_count": len(self.allowed_tool_names) if self.allowed_tool_names is not None else -1,
            "top2": self.top2,
            "model_file": self.model_file,
        }


class ChargingIntentRouter:
    """充电桩双端 Copilot 三级漏斗意图路由器单例。"""

    def __init__(self) -> None:
        self._loaded = False
        self._load_failed = False
        self._session: Any = None
        self._tokenizer: Any = None
        self._input_names: set[str] = set()
        self._id2label: dict[int, str] = {}
        self._max_len: int = 128
        self._temperature: float = 1.0
        self._model_file_name: str = ""
        self._conf_threshold: float = 0.72
        self._high_conf_threshold: float = 0.86

    def _resolve_model_dir(self) -> Path:
        settings = get_settings()
        raw = str(getattr(settings, "INTENT_ROUTER_MODEL_DIR", "") or "").strip()
        if raw:
            p = Path(raw)
            return p if p.is_absolute() else (BASE_DIR / p)
        return BASE_DIR / "models" / "intent_router"

    def warmup(self) -> bool:
        """启动期预加载 ONNX 图与 Tokenizer，消除首条请求冷启动。"""
        settings = get_settings()
        if not getattr(settings, "INTENT_ROUTER_ENABLED", True):
            return False
        self._conf_threshold = float(getattr(settings, "INTENT_ROUTER_CONFIDENCE_THRESHOLD", 0.72) or 0.72)
        self._high_conf_threshold = float(getattr(settings, "INTENT_ROUTER_HIGH_CONFIDENCE_THRESHOLD", 0.86) or 0.86)
        if self._loaded:
            return True
        if self._load_failed or not _ORT_AVAILABLE:
            return False

        model_dir = self._resolve_model_dir()
        meta_path = model_dir / "router_meta.json"
        tok_path = model_dir / "tokenizer.json"
        if not meta_path.exists() or not tok_path.exists():
            logger.info("Intent router artifacts not found at %s; using rule fallback.", model_dir)
            self._load_failed = True
            return False

        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            model_name = str(meta.get("model_file") or "model_int8.onnx")
            model_path = model_dir / model_name
            if not model_path.exists():
                alt = model_dir / "model_int8.onnx"
                model_path = alt if alt.exists() else (model_dir / "model_fp32.onnx")
            if not model_path.exists():
                self._load_failed = True
                return False

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.enable_mem_pattern = False
            opts.enable_cpu_mem_arena = False
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
            self._input_names = {i.name for i in self._session.get_inputs()}

            self._tokenizer = Tokenizer.from_file(str(tok_path))
            self._max_len = int(meta.get("max_length", 128) or 128)
            self._tokenizer.enable_truncation(max_length=self._max_len)

            self._id2label = {int(k): str(v) for k, v in (meta.get("id2label") or {}).items()}
            self._temperature = max(0.5, min(5.0, float(meta.get("temperature", 1.0) or 1.0)))
            self._model_file_name = model_path.name
            self._loaded = True
            # 一次极短空预热让 ORT 完成线程池初始化
            self._infer_raw("预热")
            logger.info(
                "Loaded ChargingIntentRouter: %s (T=%.3f, labels=%d)",
                model_path,
                self._temperature,
                len(self._id2label),
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to load ChargingIntentRouter: %s", exc)
            self._load_failed = True
            return False

    @property
    def is_ready(self) -> bool:
        return self._loaded or self.warmup()

    def _infer_raw(self, text: str) -> tuple[str, float, list[dict[str, Any]]]:
        enc = self._tokenizer.encode(text)
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._input_names:
            feed["token_type_ids"] = np.array([enc.type_ids], dtype=np.int64)
        logits = self._session.run(None, feed)[0][0]
        probs = _softmax_np(logits / self._temperature)
        order = np.argsort(-probs)
        top_idx = int(order[0])
        top2 = [
            {"label": self._id2label.get(int(i), str(i)), "prob": round(float(probs[int(i)]), 4)}
            for i in order[:2]
        ]
        return self._id2label.get(top_idx, "multi_domain"), float(probs[top_idx]), top2

    def _l0_rule_check(self, message_text: str) -> Optional[str]:
        txt = (message_text or "").strip()
        if not txt:
            return "chitchat"
        compact = re.sub(r"[\s,，。！!？?~～.、…]+", "", txt).lower()
        if compact in _CHITCHAT_EXACT:
            return "chitchat"
        # 精确故障/备件码且不含多跳连接词 → 100% 走知识库快车道
        if _EXACT_CODE_RE.search(txt) and not _MULTI_HINT_RE.search(txt):
            return "kb_troubleshoot"
        return None

    def _build_decision(
        self,
        *,
        domain: str,
        confidence: float,
        source: str,
        is_admin: bool,
        latency_ms: float,
        top2: list[dict[str, Any]],
    ) -> RouteDecision:
        conf_thr = self._conf_threshold
        high_thr = self._high_conf_threshold

        # 低置信或明确 multi_domain → L2 安全升级到全量 RBAC 工具 ReAct
        if source != "l0_rule" and (domain == "multi_domain" or confidence < conf_thr):
            return RouteDecision(
                domain=domain,
                confidence=confidence,
                source="l2_escalated",
                latency_ms=latency_ms,
                escalate_to_full_react=True,
                allowed_tool_names=None,
                top2=top2,
                model_file=self._model_file_name,
            )

        # RBAC 越权拦截：一线员工高置信询问全平台/团队/全员统计
        if domain == "admin_analytics" and not is_admin:
            if source == "l0_rule" or confidence >= max(0.75, conf_thr):
                return RouteDecision(
                    domain=domain,
                    confidence=confidence,
                    source=source,
                    latency_ms=latency_ms,
                    rbac_blocked=True,
                    allowed_tool_names=set(),
                    top2=top2,
                    model_file=self._model_file_name,
                )
            return RouteDecision(
                domain=domain,
                confidence=confidence,
                source="l2_escalated",
                latency_ms=latency_ms,
                escalate_to_full_react=True,
                allowed_tool_names=None,
                top2=top2,
                model_file=self._model_file_name,
            )

        # 纯寒暄快车道（省掉主模型 Token）
        if domain == "chitchat" and (source == "l0_rule" or confidence >= high_thr):
            return RouteDecision(
                domain=domain,
                confidence=confidence,
                source=source,
                latency_ms=latency_ms,
                fast_chitchat=True,
                allowed_tool_names=set(),
                top2=top2,
                model_file=self._model_file_name,
            )

        # 知识排查域：强制触发 RAG V3 查证护栏，收敛工具至 rag_search_knowledge（管理员/员工共用）
        if domain == "kb_troubleshoot":
            return RouteDecision(
                domain=domain,
                confidence=confidence,
                source=source,
                latency_ms=latency_ms,
                force_kb_grounding=True,
                allowed_tool_names=set(DOMAIN_TOOLS["kb_troubleshoot"]),
                top2=top2,
                model_file=self._model_file_name,
            )

        # 单一业务域：仅挂载该域工具子集（物理去掉无权限工具）
        tools = set(DOMAIN_TOOLS.get(domain, set()))
        if not is_admin:
            tools -= _ADMIN_ONLY_TOOLS
        if not tools:
            return RouteDecision(
                domain=domain,
                confidence=confidence,
                source="l2_escalated",
                latency_ms=latency_ms,
                escalate_to_full_react=True,
                allowed_tool_names=None,
                top2=top2,
                model_file=self._model_file_name,
            )

        return RouteDecision(
            domain=domain,
            confidence=confidence,
            source=source,
            latency_ms=latency_ms,
            allowed_tool_names=tools,
            top2=top2,
            model_file=self._model_file_name,
        )

    def classify(
        self,
        message_text: str,
        *,
        is_admin: bool = False,
        prev_context: str = "",
    ) -> RouteDecision:
        """执行 L0 → L1 → L2 三级漏斗分类，永不抛出异常。"""
        t0 = time.perf_counter()
        raw = (message_text or "").strip()

        # L0 确定性高精准规则
        l0 = self._l0_rule_check(raw)
        if l0 is not None:
            ms = (time.perf_counter() - t0) * 1000.0
            return self._build_decision(
                domain=l0,
                confidence=1.0,
                source="l0_rule",
                is_admin=is_admin,
                latency_ms=ms,
                top2=[{"label": l0, "prob": 1.0}],
            )

        # L1 本地 INT8 ONNX 推理
        if not self.is_ready:
            ms = (time.perf_counter() - t0) * 1000.0
            return RouteDecision(
                domain="multi_domain",
                confidence=0.0,
                source="rule_fallback",
                latency_ms=ms,
                escalate_to_full_react=True,
                allowed_tool_names=None,
            )

        try:
            ctx = (prev_context or "").strip()[:48]
            query_text = f"[上轮:{ctx}] {raw}" if ctx else raw
            domain, conf, top2 = self._infer_raw(query_text)
            ms = (time.perf_counter() - t0) * 1000.0
            return self._build_decision(
                domain=domain,
                confidence=conf,
                source="l1_onnx",
                is_admin=is_admin,
                latency_ms=ms,
                top2=top2,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("ChargingIntentRouter inference failed: %s", exc)
            ms = (time.perf_counter() - t0) * 1000.0
            return RouteDecision(
                domain="multi_domain",
                confidence=0.0,
                source="rule_fallback",
                latency_ms=ms,
                escalate_to_full_react=True,
                allowed_tool_names=None,
            )


charging_intent_router = ChargingIntentRouter()
