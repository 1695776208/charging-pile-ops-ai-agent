from __future__ import annotations

import hashlib
import os
import re
import time
from typing import Any, AsyncIterator, Optional

from app.core.config import get_settings
from app.core.observability import metrics_registry

# 启动期预加载，避免首个用户请求触发懒加载导致 20s+ 冷启动抖动
try:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
except Exception:  # pragma: no cover - 可选依赖兜底
    HumanMessage = SystemMessage = ChatOpenAI = None  # type: ignore[assignment]

try:
    from openai import AsyncOpenAI
except Exception:  # pragma: no cover - 可选依赖兜底
    AsyncOpenAI = None  # type: ignore[assignment]


def clean_plain_text(text: str, max_len: int = 1200) -> str:
    """Strip ugly Markdown markup (##, **, |---|, code fences) into crisp plain Chinese prose."""
    if not text:
        return ""
    s = str(text)
    s = re.sub(r"```[\s\S]*?```", "", s)
    s = re.sub(r"^\s*\|[\s\-:|]+\|\s*$", "", s, flags=re.MULTILINE)
    s = re.sub(r"\|\s*", " ", s)
    s = re.sub(r"^\s*#{1,6}\s*", "", s, flags=re.MULTILINE)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"^\s*[-*•]\s+", "• ", s, flags=re.MULTILINE)
    s = re.sub(r"---+", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()
    return s[:max_len]


class LLMGateway:
    """Dual-engine live LLM adapter with client singleton cache (HTTP Keep-Alive pool):
    1) Primary: DeepSeek API (deepseek-chat)
    2) Automatic Failover: Zhipu GLM API (glm-4-flash / OpenAI-compatible endpoint)
    3) Offline/Timeout Protection: Structured deterministic fallback (Section 4.1 & 11)
    """

    def __init__(self) -> None:
        self._chat_clients: dict[tuple[Any, ...], Any] = {}
        self._openai_clients: dict[tuple[Any, ...], Any] = {}

    @staticmethod
    def _key_fingerprint(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]

    def _get_chat_client(self, provider: dict[str, str], temperature: float, timeout: int) -> Any:
        if ChatOpenAI is None:
            raise RuntimeError("langchain_openai is not installed")
        key = (
            provider["name"],
            provider["base_url"],
            provider["model"],
            self._key_fingerprint(provider["api_key"]),
            round(float(temperature), 2),
            int(timeout),
        )
        client = self._chat_clients.get(key)
        if client is None:
            client = ChatOpenAI(
                model=provider["model"],
                api_key=provider["api_key"],
                base_url=provider["base_url"],
                temperature=temperature,
                timeout=timeout,
                max_retries=1,
            )
            self._chat_clients[key] = client
        return client

    def _get_openai_client(self, provider: dict[str, str], timeout: int) -> Any:
        if AsyncOpenAI is None:
            raise RuntimeError("openai is not installed")
        key = (
            provider["name"],
            provider["base_url"],
            self._key_fingerprint(provider["api_key"]),
            int(timeout),
        )
        client = self._openai_clients.get(key)
        if client is None:
            client = AsyncOpenAI(
                api_key=provider["api_key"],
                base_url=provider["base_url"],
                timeout=timeout,
                max_retries=1,
            )
            self._openai_clients[key] = client
        return client

    def warmup(self) -> None:
        """启动时预构建客户端单例（不消耗 Token），消除首调懒加载冷启动。"""
        settings = get_settings()
        for provider in self._provider_chain():
            try:
                if ChatOpenAI is not None:
                    self._get_chat_client(provider, settings.LLM_TEMPERATURE, settings.LLM_TIMEOUT_SECONDS)
                if AsyncOpenAI is not None:
                    self._get_openai_client(provider, settings.LLM_TIMEOUT_SECONDS)
            except Exception:
                pass

    async def aclose(self) -> None:
        """服务关闭时优雅释放复用中的异步 HTTP 连接池。"""
        for client in self._openai_clients.values():
            try:
                await client.close()
            except Exception:
                pass
        self._openai_clients.clear()
        self._chat_clients.clear()

    def _provider_chain(self) -> list[dict[str, str]]:
        settings = get_settings()
        if os.getenv("DISABLE_LIVE_LLM", "").lower() in ("1", "true", "yes"):
            return []

        chain: list[dict[str, str]] = []
        deepseek_entry = (
            {
                "name": "deepseek",
                "base_url": settings.LLM_BASE_URL,
                "api_key": settings.LLM_API_KEY,
                "model": settings.LLM_MODEL,
            }
            if settings.LLM_API_KEY
            else None
        )
        zhipu_entry = (
            {
                "name": "zhipu",
                "base_url": settings.ZHIPU_BASE_URL,
                "api_key": settings.ZHIPU_API_KEY,
                "model": settings.ZHIPU_MODEL,
            }
            if settings.ZHIPU_API_KEY
            else None
        )

        if settings.LLM_PROVIDER.lower() == "zhipu":
            if zhipu_entry:
                chain.append(zhipu_entry)
            if deepseek_entry:
                chain.append(deepseek_entry)
        else:
            if deepseek_entry:
                chain.append(deepseek_entry)
            if zhipu_entry:
                chain.append(zhipu_entry)
        return chain

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        fallback_text: str,
        agent_name: str = "assistant",
        temperature: Optional[float] = None,
        prefer_provider: Optional[str] = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        t0 = time.perf_counter()
        chain = self._provider_chain()

        if prefer_provider:
            chain.sort(key=lambda p: 0 if p["name"] == prefer_provider.lower() else 1)

        last_err: Optional[str] = None
        for provider in chain:
            try:
                temp = temperature if temperature is not None else settings.LLM_TEMPERATURE
                llm = self._get_chat_client(provider, temp, settings.LLM_TIMEOUT_SECONDS)
                resp = await llm.ainvoke(
                    [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
                )
                text = str(resp.content).strip()
                if not text:
                    raise ValueError("Empty LLM response")
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                usage = getattr(resp, "response_metadata", {}).get("token_usage", {}) or {}
                metrics_registry.inc_agent_event(f"llm_success_{provider['name']}_{agent_name}")
                return {
                    "text": text,
                    "provider": provider["name"],
                    "model": provider["model"],
                    "mode": "live_llm",
                    "duration_ms": elapsed_ms,
                    "prompt_tokens": int(usage.get("prompt_tokens", len(user_prompt) // 3)),
                    "completion_tokens": int(usage.get("completion_tokens", len(text) // 3)),
                }
            except Exception as exc:
                last_err = f"{provider['name']}:{exc}"
                metrics_registry.inc_agent_event(f"llm_error_{provider['name']}")
                metrics_registry.inc_agent_event("llm_error")
                metrics_registry.push_alert(
                    "llm_call_error",
                    "warning",
                    f"LLM({provider['name']}/{provider['model']})调用异常，尝试切换备用模型或降级 ({agent_name})",
                )

        elapsed_ms = max(12, int((time.perf_counter() - t0) * 1000))
        metrics_registry.inc_agent_event(f"llm_fallback_{agent_name}")
        return {
            "text": fallback_text,
            "provider": "deterministic",
            "model": f"{settings.LLM_MODEL}(deterministic-assisted)",
            "mode": "structured_fallback",
            "duration_ms": elapsed_ms,
            "prompt_tokens": len(system_prompt + user_prompt) // 4,
            "completion_tokens": len(fallback_text) // 4,
            "fallback_reason": last_err,
        }

    async def chat_with_tools(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: Optional[float] = None,
    ) -> Optional[dict[str, Any]]:
        """OpenAI-compatible native Function Calling (DeepSeek primary -> Zhipu GLM failover).

        Returns dict with keys: content, tool_calls, provider, model, or None when live LLM disabled/unavailable.
        """
        settings = get_settings()
        chain = self._provider_chain()
        if not chain:
            return None

        for provider in chain:
            try:
                client = self._get_openai_client(provider, settings.LLM_TIMEOUT_SECONDS)
                resp = await client.chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    tools=tools if tools else None,
                    tool_choice="auto" if tools else None,
                    temperature=temperature if temperature is not None else 0.25,
                )
                msg = resp.choices[0].message
                tcalls = []
                for tc in msg.tool_calls or []:
                    tcalls.append(
                        {
                            "id": tc.id,
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        }
                    )
                metrics_registry.inc_agent_event(f"llm_toolchat_success_{provider['name']}")
                return {
                    "content": (msg.content or "").strip(),
                    "tool_calls": tcalls,
                    "provider": provider["name"],
                    "model": provider["model"],
                }
            except Exception as exc:
                metrics_registry.inc_agent_event(f"llm_toolchat_error_{provider['name']}")
                continue
        return None

    async def stream_chat_with_tools(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: Optional[float] = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """OpenAI 兼容流式 Function Calling（主引擎 DeepSeek -> 失败自动切智谱 GLM）。

        产出事件字典：
        - `{"type": "token", "delta": str, "provider": str, "model": str}`
        - `{"type": "final", "content": str, "tool_calls": list, "provider": str, "model": str}`
        - `{"type": "unavailable"}`（所有在线引擎不可用或已禁用）
        """
        settings = get_settings()
        chain = self._provider_chain()
        if not chain:
            yield {"type": "unavailable"}
            return

        for provider in chain:
            emitted_any = False
            try:
                client = self._get_openai_client(provider, settings.LLM_TIMEOUT_SECONDS)
                stream = await client.chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    tools=tools if tools else None,
                    tool_choice="auto" if tools else None,
                    temperature=temperature if temperature is not None else 0.25,
                    stream=True,
                )
                text_parts: list[str] = []
                tc_map: dict[int, dict[str, str]] = {}

                async for chunk in stream:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    if delta is None:
                        continue

                    d_content = getattr(delta, "content", None)
                    if d_content:
                        text_parts.append(d_content)
                        emitted_any = True
                        yield {
                            "type": "token",
                            "delta": d_content,
                            "provider": provider["name"],
                            "model": provider["model"],
                        }

                    d_tcs = getattr(delta, "tool_calls", None) or []
                    for tc in d_tcs:
                        idx = int(getattr(tc, "index", 0) or 0)
                        slot = tc_map.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        tc_id = getattr(tc, "id", None)
                        if tc_id:
                            slot["id"] = tc_id
                        fn = getattr(tc, "function", None)
                        if fn is not None:
                            fn_name = getattr(fn, "name", None)
                            if fn_name:
                                slot["name"] += fn_name
                            fn_args = getattr(fn, "arguments", None)
                            if fn_args:
                                slot["arguments"] += fn_args

                tcalls = [tc_map[k] for k in sorted(tc_map.keys()) if tc_map[k]["name"]]
                for i_tc, item in enumerate(tcalls):
                    if not item["id"]:
                        item["id"] = f"call_stream_{i_tc}"
                    if not item["arguments"]:
                        item["arguments"] = "{}"

                metrics_registry.inc_agent_event(f"llm_toolchat_stream_success_{provider['name']}")
                yield {
                    "type": "final",
                    "content": "".join(text_parts).strip(),
                    "tool_calls": tcalls,
                    "provider": provider["name"],
                    "model": provider["model"],
                }
                return
            except Exception:
                metrics_registry.inc_agent_event(f"llm_toolchat_stream_error_{provider['name']}")
                # 若已经向前端吐过部分 token，不要再换模型重复拼接半截答案
                if emitted_any:
                    return
                continue

        yield {"type": "unavailable"}

    def configured_providers(self) -> dict[str, Any]:
        settings = get_settings()
        return {
            "primary_provider": settings.LLM_PROVIDER,
            "deepseek_configured": bool(settings.LLM_API_KEY),
            "deepseek_model": settings.LLM_MODEL,
            "zhipu_configured": bool(settings.ZHIPU_API_KEY),
            "zhipu_model": settings.ZHIPU_MODEL,
            "zhipu_embedding_model": settings.ZHIPU_EMBEDDING_MODEL,
        }


llm_gateway = LLMGateway()
