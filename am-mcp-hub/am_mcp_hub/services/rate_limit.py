"""Speed limits for the MCP endpoint. Identity has its own copy: they build separately."""

from __future__ import annotations

import ipaddress
import logging
import math
import os
import time
import uuid
from typing import Any

from am_mcp_hub.core.config import get_settings

logger = logging.getLogger(__name__)

_RETRY_REDIS_AFTER = 30
_MAX_LOCAL_KEYS = 10_000
_now = time.time


class SlidingWindowLimiter:
    """Counts hits in a moving window, in Redis so every replica sees the same count.

    Without Redis it counts in memory. If Redis is configured but failing, each
    replica allows a third of the limit until Redis answers again.
    """

    def __init__(self, redis: Any | None = None) -> None:
        self._redis = redis
        self._retry_at = 0.0
        self._local: dict[str, list[float]] = {}

    async def check(self, key: str, limit: int, window: int = 60) -> int | None:
        """Count one hit. None means allowed, else the seconds to wait."""
        return await self._run(key, limit, window, record=True)

    async def peek(self, key: str, limit: int, window: int = 60) -> int | None:
        """Like `check`, without counting a hit."""
        return await self._run(key, limit, window, record=False)

    async def _run(self, key: str, limit: int, window: int, *, record: bool) -> int | None:
        now = _now()
        if self._redis is not None:
            if now >= self._retry_at:
                try:
                    return await self._in_redis(key, limit, window, now, record)
                except Exception as exc:  # noqa: BLE001
                    logger.error("Rate limit store unavailable: %s", type(exc).__name__)
                    self._retry_at = now + _RETRY_REDIS_AFTER
            limit = max(1, limit // 3)
        return self._in_memory(key, limit, window, now, record)

    async def _in_redis(
        self, key: str, limit: int, window: int, now: float, record: bool
    ) -> int | None:
        key = f"ratelimit:{key}"
        member = f"{now}:{uuid.uuid4().hex}"
        pipe = self._redis.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, now - window)
        if record:
            pipe.zadd(key, {member: now})
        pipe.zcard(key)
        pipe.zrange(key, 0, 0, withscores=True)
        pipe.expire(key, window)
        results = await pipe.execute()
        count, oldest = results[-3], results[-2]
        if (count <= limit) if record else (count < limit):
            return None
        if record:
            await self._redis.zrem(key, member)  # refused hits are not counted
        return _wait(oldest[0][1] if oldest else now, window, now)

    def _in_memory(
        self, key: str, limit: int, window: int, now: float, record: bool
    ) -> int | None:
        if len(self._local) >= _MAX_LOCAL_KEYS and key not in self._local:
            self._local.pop(next(iter(self._local)))
        hits = [t for t in self._local.get(key, []) if t > now - window]
        refused = len(hits) >= limit
        if record and not refused:
            hits.append(now)
        if hits:
            self._local[key] = hits
        else:
            self._local.pop(key, None)
        return _wait(hits[0], window, now) if refused else None


def _wait(oldest: float, window: int, now: float) -> int:
    return max(1, min(window, math.ceil(oldest + window - now)))


def client_ip(request: Any) -> str:
    """The caller's address, for limits. Headers are believed only from our own proxy."""
    peer = request.client.host if request.client else "unknown"
    try:
        behind_proxy = ipaddress.ip_address(peer).is_private
    except ValueError:
        behind_proxy = False
    if not behind_proxy:
        return peer
    names = ["x-real-ip"]
    if os.getenv("TRUST_CLOUDFLARE") == "1":
        names.insert(0, "cf-connecting-ip")
    for name in names:
        value = (request.headers.get(name) or "").split(",")[0].strip()
        if value:
            return value
    return peer


def connect_redis(url: str) -> Any | None:
    if not url:
        return None
    from redis.asyncio import from_url

    return from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)


_limiter: SlidingWindowLimiter | None = None


def get_limiter() -> SlidingWindowLimiter:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowLimiter(connect_redis(get_settings().redis_url))
    return _limiter


def reset() -> None:
    global _limiter
    _limiter = None
