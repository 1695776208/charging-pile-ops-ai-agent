from __future__ import annotations

import json
import time
from collections import defaultdict
from typing import Any, Optional

from app.core.config import get_settings


class CacheManager:
    """Async Redis cache with transparent in-memory TTL & rate-limit fallback for local/test runs."""

    def __init__(self) -> None:
        self._redis = None
        self._redis_failed = False
        self._memory: dict[str, tuple[float, Any]] = {}
        self._rate_buckets: dict[str, list[float]] = defaultdict(list)
        self.hits = 0
        self.misses = 0

    async def _get_redis(self):
        settings = get_settings()
        if not settings.REDIS_URL or self._redis_failed:
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis

                client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
                await client.ping()
                self._redis = client
            except Exception:
                self._redis_failed = True
                self._redis = None
        return self._redis

    async def get(self, key: str) -> Optional[Any]:
        r = await self._get_redis()
        if r is not None:
            try:
                raw = await r.get(key)
                if raw is None:
                    self.misses += 1
                    return None
                self.hits += 1
                return json.loads(raw)
            except Exception:
                pass
        entry = self._memory.get(key)
        if not entry:
            self.misses += 1
            return None
        expire_at, val = entry
        if expire_at and time.time() > expire_at:
            self._memory.pop(key, None)
            self.misses += 1
            return None
        self.hits += 1
        return val

    async def set(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        r = await self._get_redis()
        if r is not None:
            try:
                await r.set(key, json.dumps(value, ensure_ascii=False, default=str), ex=ttl_seconds)
                return
            except Exception:
                pass
        expire_at = time.time() + ttl_seconds if ttl_seconds > 0 else 0.0
        self._memory[key] = (expire_at, value)

    async def delete(self, key: str) -> None:
        r = await self._get_redis()
        if r is not None:
            try:
                await r.delete(key)
            except Exception:
                pass
        self._memory.pop(key, None)

    async def check_rate_limit(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        now = time.time()
        r = await self._get_redis()
        if r is not None:
            try:
                redis_key = f"rl:{key}:{int(now // window_seconds)}"
                count = await r.incr(redis_key)
                if count == 1:
                    await r.expire(redis_key, window_seconds + 2)
                return count <= limit
            except Exception:
                pass
        bucket = self._rate_buckets[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.pop(0)
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True

    def stats(self) -> dict[str, Any]:
        total = self.hits + self.misses
        hit_rate = round(self.hits / total, 4) if total else 1.0
        return {
            "backend": "redis" if self._redis is not None else "memory_fallback",
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": hit_rate,
            "cached_keys": len(self._memory),
        }


cache_manager = CacheManager()
