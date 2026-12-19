"""Server-side Redis Authentication & Action State Machine (docs/03_LLD_CONTROL_PLANE.md §§1–3).

Fail-closed: any Redis connectivity error raises ControlPlaneUnavailableError (HTTP 503).
"""
from __future__ import annotations

import datetime as dt
import json
import secrets
from enum import Enum
from typing import Any

from app.control_plane.errors import (
    ConfirmationRequiredError,
    ConfirmationRequiresNewTurnError,
    ControlPlaneUnavailableError,
    ResourceNotFoundError,
)

SESSION_TTL_SEC = 1800
STAGE_TTL_SEC = 60

# Atomic Lua script for single-use confirmation token consumption (LLD §3)
COMMIT_STAGE_LUA = """
local state = redis.call("HGET", KEYS[1], "state")
if state ~= "ACTION_STAGED" then
  return {"ERR_STATE", state or "MISSING"}
end

local stored_token = redis.call("HGET", KEYS[2], "confirm_token")
if not stored_token then
  redis.call("HSET", KEYS[1], "state", "AUTH_VERIFIED")
  return {"ERR_EXPIRED", "Staged confirmation expired"}
end

if stored_token ~= ARGV[1] then
  return {"ERR_TOKEN_MISMATCH", "Invalid confirmation token"}
end

local readback_sent = redis.call("HGET", KEYS[2], "readback_sent")
if readback_sent ~= "1" then
  return {"ERR_NO_READBACK", "Mandatory verbal read-back not yet sent"}
end

local staged_turn = tonumber(redis.call("HGET", KEYS[2], "staged_at_turn") or "999999")
local current_turn = tonumber(ARGV[2])
if current_turn <= staged_turn then
  return {"ERR_SAME_TURN", "Confirmation must occur in a subsequent caller turn"}
end

local payload = redis.call("HGETALL", KEYS[2])
redis.call("DEL", KEYS[2])
redis.call("HSET", KEYS[1], "state", "CONFIRMED_EXECUTED")
return {"OK", payload}
"""


class SessionState(str, Enum):  # noqa: UP042
    UNVERIFIED = "UNVERIFIED"
    OTP_PENDING = "OTP_PENDING"
    AUTH_VERIFIED = "AUTH_VERIFIED"
    ACTION_STAGED = "ACTION_STAGED"
    CONFIRMED_EXECUTED = "CONFIRMED_EXECUTED"
    AUTH_LOCKED = "AUTH_LOCKED"
    ESCALATED = "ESCALATED"
    CLOSED = "CLOSED"


def _decode(val: Any) -> Any:
    if isinstance(val, bytes):
        return val.decode("utf-8")
    if isinstance(val, dict):
        return {_decode(k): _decode(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_decode(v) for v in val]
    return val


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


class RedisFSM:
    """Manages session authority, active entity slots, staged tokens, and runtime kill-switches."""

    def __init__(self, redis_client: Any, prefix: str = "auv:v1") -> None:
        self.redis = redis_client
        self.prefix = prefix

    def sess_key(self, session_id: str) -> str:
        return f"{self.prefix}:sess:{session_id}"

    def otp_key(self, session_id: str) -> str:
        return f"{self.prefix}:otp:{session_id}"

    def stage_key(self, session_id: str) -> str:
        return f"{self.prefix}:stage:{session_id}"

    def slots_key(self, session_id: str) -> str:
        return f"{self.prefix}:slots:{session_id}"

    def flags_key(self) -> str:
        return f"{self.prefix}:flags"

    async def _guard(self, coro: Any) -> Any:
        try:
            return await coro
        except ControlPlaneUnavailableError:
            raise
        except Exception as exc:
            raise ControlPlaneUnavailableError(
                "Security control plane is temporarily unavailable. Please try again or speak with a human agent.",
                details={"dependency": "redis"},
            ) from exc

    async def create_session(
        self,
        *,
        preferred_language: str = "auto",
        provider_stack: str = "aws",
        consent_granted: bool = True,
    ) -> dict[str, Any]:
        today = dt.datetime.now(dt.UTC).strftime("%Y%m%d")
        session_id = f"sess_{secrets.token_hex(12)}"
        interaction_id = f"AUV-{today}-{secrets.randbelow(90000) + 10000}"
        now = _now_iso()
        mapping = {
            "session_id": session_id,
            "interaction_id": interaction_id,
            "state": SessionState.UNVERIFIED.value,
            "verified_cif_id": "",
            "customer_display_name": "",
            "auth_verified_at": "",
            "preferred_lang": preferred_language,
            "current_turn": "0",
            "consent_granted": "1" if consent_granted else "0",
            "low_conf_streak": "0",
            "frustration_score": "0.0",
            "provider_stack": provider_stack,
            "created_at": now,
        }
        sk = self.sess_key(session_id)
        await self._guard(self.redis.hset(sk, mapping=mapping))
        await self._guard(self.redis.expire(sk, SESSION_TTL_SEC))
        return mapping

    async def get_session(self, session_id: str) -> dict[str, str]:
        data = _decode(await self._guard(self.redis.hgetall(self.sess_key(session_id))))
        if not data:
            raise ResourceNotFoundError(f"Session {session_id} not found or expired.")
        await self._guard(self.redis.expire(self.sess_key(session_id), SESSION_TTL_SEC))
        return data

    async def advance_turn(self, session_id: str) -> int:
        sk = self.sess_key(session_id)
        await self.get_session(session_id)
        turn = int(await self._guard(self.redis.hincrby(sk, "current_turn", 1)))
        await self._guard(self.redis.expire(sk, SESSION_TTL_SEC))
        return turn

    async def set_state(self, session_id: str, new_state: SessionState, extra: dict[str, str] | None = None) -> None:
        fields = {"state": new_state.value}
        if extra:
            fields.update(extra)
        await self._guard(self.redis.hset(self.sess_key(session_id), mapping=fields))

    async def get_slots(self, session_id: str) -> dict[str, str]:
        return _decode(await self._guard(self.redis.hgetall(self.slots_key(session_id)))) or {}

    async def update_slots(self, session_id: str, updates: dict[str, Any]) -> None:
        encoded = {
            k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v))
            for k, v in updates.items()
        }
        slk = self.slots_key(session_id)
        await self._guard(self.redis.hset(slk, mapping=encoded))
        await self._guard(self.redis.expire(slk, SESSION_TTL_SEC))

    async def stage_action(self, session_id: str, payload: dict[str, str]) -> dict[str, str]:
        """Stage (or restage on mid-sentence correction) a sensitive card action with 60s TTL."""
        sess = await self.get_session(session_id)
        stk = self.stage_key(session_id)
        # Invalidate any previously staged token (mid-sentence correction / restaging)
        await self._guard(self.redis.delete(stk))

        token = secrets.token_urlsafe(24)
        staged = {
            **payload,
            "confirm_token": token,
            "idempotency_key": token,
            "staged_at_turn": str(sess.get("current_turn", "0")),
            "readback_sent": "0",
            "staged_at": _now_iso(),
        }
        await self._guard(self.redis.hset(stk, mapping=staged))
        await self._guard(self.redis.expire(stk, STAGE_TTL_SEC))
        await self.set_state(session_id, SessionState.ACTION_STAGED)
        return staged

    async def mark_readback_sent(self, session_id: str) -> None:
        stk = self.stage_key(session_id)
        exists = await self._guard(self.redis.exists(stk))
        if exists:
            await self._guard(self.redis.hset(stk, "readback_sent", "1"))

    async def consume_staged_action(self, session_id: str, confirm_token: str) -> dict[str, str]:
        """Atomically validate and consume a single-use staged confirmation token via Lua."""
        sess = await self.get_session(session_id)
        current_turn = str(sess.get("current_turn", "0"))
        res = _decode(
            await self._guard(
                self.redis.eval(
                    COMMIT_STAGE_LUA,
                    2,
                    self.sess_key(session_id),
                    self.stage_key(session_id),
                    confirm_token,
                    current_turn,
                )
            )
        )
        status, detail = res[0], res[1]
        iid = sess.get("interaction_id")
        if status == "OK":
            if isinstance(detail, dict):
                return detail
            # Redis HGETALL inside Lua returns flat list [k1, v1, k2, v2, ...]
            return {detail[i]: detail[i + 1] for i in range(0, len(detail), 2)}
        if status == "ERR_SAME_TURN":
            raise ConfirmationRequiresNewTurnError(
                "Confirmation must happen in a separate turn after reading back the action details.",
                interaction_id=iid,
            )
        raise ConfirmationRequiredError(
            f"Cannot commit action: {detail}",
            details={"reason": status},
            interaction_id=iid,
        )

    async def cancel_staged_action(self, session_id: str) -> None:
        sess = await self.get_session(session_id)
        await self._guard(self.redis.delete(self.stage_key(session_id)))
        if sess.get("state") == SessionState.ACTION_STAGED.value:
            await self.set_state(session_id, SessionState.AUTH_VERIFIED)

    async def handle_ws_reconnect(self, session_id: str) -> None:
        """Expire any staged card mutation on WebSocket reconnect so it can never silently commit."""
        await self.cancel_staged_action(session_id)

    async def close_session(self, session_id: str) -> dict[str, str]:
        await self.get_session(session_id)
        await self._guard(self.redis.delete(self.otp_key(session_id), self.stage_key(session_id)))
        await self.set_state(session_id, SessionState.CLOSED, {"closed_at": _now_iso()})
        return await self.get_session(session_id)

    async def get_flags(self) -> dict[str, str]:
        defaults = {
            "voice_enabled": "1",
            "card_writes_enabled": "1",
            "active_provider": "aws",
            "kb_strict_mode": "1",
        }
        stored = _decode(await self._guard(self.redis.hgetall(self.flags_key()))) or {}
        return {**defaults, **stored}

    async def update_flags(self, updates: dict[str, Any]) -> dict[str, str]:
        encoded = {}
        for k, v in updates.items():
            if k in {"voice_enabled", "card_writes_enabled", "kb_strict_mode"}:
                encoded[k] = "1" if bool(v) else "0"
            elif k == "active_provider" and v == "aws":
                encoded[k] = str(v)
        if encoded:
            await self._guard(self.redis.hset(self.flags_key(), mapping=encoded))
        return await self.get_flags()
