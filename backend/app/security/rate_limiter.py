"""Redis-backed fixed-window rate limiter (docs/03_LLD_CONTROL_PLANE.md §2).

Fail-closed: raises ControlPlaneUnavailableError (HTTP 503) if Redis is unreachable.
"""
from __future__ import annotations

from typing import Any

from app.control_plane.errors import ControlPlaneUnavailableError

# Atomic INCR + EXPIRE so a crash between the two calls can never leave a key without a TTL.
_INCR_WINDOW_LUA = """
local c = redis.call("INCR", KEYS[1])
if c == 1 then redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1])) end
return c
"""


class RedisRateLimiter:
    def __init__(self, redis_client: Any, prefix: str = "auv:v1") -> None:
        self.redis = redis_client
        self.prefix = prefix

    async def _allow(self, key: str, limit: int, window_sec: int) -> bool:
        try:
            count = int(await self.redis.eval(_INCR_WINDOW_LUA, 1, key, window_sec))
            return count <= limit
        except Exception as exc:
            raise ControlPlaneUnavailableError(
                "Security control plane is temporarily unavailable. Please try again shortly.",
                details={"dependency": "redis"},
            ) from exc

    async def allow_custom(self, name: str, limit: int, window_sec: int) -> bool:
        return await self._allow(f"{self.prefix}:rl:{name}", limit, window_sec)

    async def allow_auth_request(self, client_ip: str, limit: int = 15, window_sec: int = 300) -> bool:
        return await self._allow(f"{self.prefix}:rl:auth:{client_ip}", limit, window_sec)

    async def allow_ws_connection(self, client_ip: str, limit: int = 5, window_sec: int = 60) -> bool:
        return await self._allow(f"{self.prefix}:rl:ws:{client_ip}", limit, window_sec)
