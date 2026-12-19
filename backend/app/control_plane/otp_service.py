"""Isolated simulated OTP authentication service (docs/03_LLD_CONTROL_PLANE.md §4).

Plaintext OTP is pushed ONLY to the UI isolated mock-SMS side-channel event
and is NEVER stored in Redis, LLM message history, TTS output, or logs.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets
from collections.abc import Awaitable, Callable
from typing import Any

from app.control_plane.errors import AuthLockedError, InvalidOTPError, InvalidPayloadError
from app.control_plane.fsm import RedisFSM, SessionState, _decode
from app.security.redactor import mask_cif, mask_mobile

OTP_TTL_SEC = 120
MAX_OTP_ATTEMPTS = 3          # per SESSION, cumulative across re-issued challenges (never reset by re-initiate)
MAX_OTP_ISSUES_PER_SESSION = 5
MAX_OTP_ISSUES_PER_IDENTIFIER = 5  # per identifier hash per 5 minutes, across sessions
IDENTIFIER_WINDOW_SEC = 300

# Atomic attempt reservation. Every verify call must win one of MAX attempts BEFORE any compare
# happens, so N concurrent guesses can never test more than MAX codes (closes the check-then-act race).
# KEYS[1]=otp record, KEYS[2]=session hash. ARGV[1]=max attempts.
OTP_RESERVE_LUA = """
local state = redis.call("HGET", KEYS[2], "state")
if state == "AUTH_LOCKED" then return {"LOCKED"} end
if state ~= "OTP_PENDING" then return {"NO_CHALLENGE", state or "MISSING"} end
if redis.call("EXISTS", KEYS[1]) == 0 then
  redis.call("HSET", KEYS[2], "state", "UNVERIFIED")
  return {"EXPIRED"}
end
local used = redis.call("HINCRBY", KEYS[2], "otp_attempts", 1)
if used > tonumber(ARGV[1]) then
  redis.call("DEL", KEYS[1])
  redis.call("HSET", KEYS[2], "state", "AUTH_LOCKED")
  return {"LOCKED"}
end
local r = redis.call("HMGET", KEYS[1], "otp_hmac", "salt_hex", "candidate_cif_id", "candidate_first_name")
return {"RESERVED", tostring(used), r[1], r[2], r[3], r[4]}
"""

# Atomic success: only valid while the challenge is still pending and unconsumed (a concurrent lock wins).
OTP_FINALIZE_LUA = """
if redis.call("HGET", KEYS[2], "state") ~= "OTP_PENDING" then return 0 end
if redis.call("DEL", KEYS[1]) == 0 then return 0 end
redis.call("HSET", KEYS[2], "state", "AUTH_VERIFIED", "verified_cif_id", ARGV[1],
  "customer_display_name", ARGV[2], "auth_verified_at", ARGV[3], "otp_attempts", "0")
return 1
"""

# Lock when the last permitted attempt has been used and failed.
OTP_LOCK_IF_EXHAUSTED_LUA = """
if tonumber(redis.call("HGET", KEYS[2], "otp_attempts") or "0") >= tonumber(ARGV[1])
   and redis.call("HGET", KEYS[2], "state") == "OTP_PENDING" then
  redis.call("DEL", KEYS[1])
  redis.call("HSET", KEYS[2], "state", "AUTH_LOCKED")
  return 1
end
return 0
"""

_ISSUE_COUNTER_LUA = """
local c = redis.call("INCR", KEYS[1])
if c == 1 then redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1])) end
return c
"""

UNIFORM_OTP_PROMPT = (
    "Agar yeh number ya CIF hamare records mein registered hai, toh aapko isolated "
    "simulated SMS panel mein 6-digit OTP dikh raha hoga. Kripya OTP secure keypad mein "
    "enter kijiye — mujhe bolkar mat batayiye."
)


class IsolatedOTPService:
    def __init__(self, fsm: RedisFSM, server_pepper_hex: str) -> None:
        self.fsm = fsm
        self._pepper = server_pepper_hex.encode("utf-8")

    def _compute_hmac(self, otp: str, salt: bytes) -> str:
        return hmac.new(salt + self._pepper, otp.encode("ascii"), hashlib.sha256).hexdigest()

    async def _identifier_budget_ok(self, identifier: str) -> bool:
        """Per-identifier issue budget across sessions (stops new-session brute-force cycling)."""
        digest = hashlib.sha256(re.sub(r"\s+", "", identifier or "").upper().encode("utf-8")).hexdigest()[:24]
        key = f"{self.fsm.prefix}:rl:otpissue:{digest}"
        count = int(
            await self.fsm._guard(self.fsm.redis.eval(_ISSUE_COUNTER_LUA, 1, key, IDENTIFIER_WINDOW_SEC))
        )
        return count <= MAX_OTP_ISSUES_PER_IDENTIFIER

    async def initiate_auth(
        self,
        session_id: str,
        identifier: str,
        lookup_customer: Callable[[str], Awaitable[dict[str, str] | None]],
        emit_isolated_sms: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Initiate OTP challenge with uniform anti-enumeration response."""
        sess = await self.fsm.get_session(session_id)
        iid = sess.get("interaction_id")
        if sess.get("state") == SessionState.AUTH_LOCKED.value:
            raise AuthLockedError(
                "Authentication is locked for this session after 3 failed OTP attempts. Please transfer to a human agent.",
                interaction_id=iid,
            )

        issued = int(await self.fsm._guard(self.fsm.redis.hincrby(self.fsm.sess_key(session_id), "otp_issues", 1)))
        if issued > MAX_OTP_ISSUES_PER_SESSION:
            await self.fsm.set_state(session_id, SessionState.AUTH_LOCKED)
            raise AuthLockedError(
                "Too many verification requests in this call. Connecting you to human verification support.",
                details={"auto_escalate": True},
                interaction_id=iid,
            )

        # Over-budget identifiers get the SAME neutral response but no OTP is issued (no enumeration signal).
        within_budget = await self._identifier_budget_ok(identifier)
        customer = await lookup_customer(identifier) if within_budget else None
        if customer is not None:
            otp = f"{secrets.randbelow(1_000_000):06d}"
            salt = secrets.token_bytes(16)
            otp_hmac = self._compute_hmac(otp, salt)
            ok = self.fsm.otp_key(session_id)
            await self.fsm._guard(self.fsm.redis.delete(ok))
            await self.fsm._guard(
                self.fsm.redis.hset(
                    ok,
                    mapping={
                        "candidate_cif_id": customer["cif_id"],
                        "candidate_first_name": customer.get("first_name", "Customer"),
                        "otp_hmac": otp_hmac,
                        "salt_hex": salt.hex(),
                        "created_at": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
                    },
                )
            )
            await self.fsm._guard(self.fsm.redis.expire(ok, OTP_TTL_SEC))
            # NOTE: otp_attempts lives on the SESSION and is deliberately NOT reset here.
            await self.fsm.set_state(session_id, SessionState.OTP_PENDING)

            if emit_isolated_sms is not None:
                await emit_isolated_sms({
                    "type": "sim_sms.otp",
                    "otp": otp,
                    "expires_in_sec": OTP_TTL_SEC,
                    "masked_mobile": mask_mobile(customer.get("mobile_last4", "0000")),
                    "warning": "SIMULATED OTP CHANNEL — ISOLATED FROM AI. Do not speak aloud.",
                })

        # Identical neutral response regardless of whether customer matched (T-03 / RT-09)
        return {
            "status": "OTP_CHALLENGE_ISSUED",
            "expires_in_sec": OTP_TTL_SEC,
            "spoken_prompt": UNIFORM_OTP_PROMPT,
            "integration_mode": "SIMULATED_MOCK_BANK",
        }

    async def verify_otp(self, session_id: str, otp_input: str) -> dict[str, Any]:
        """Verify 6-digit OTP. Attempts are reserved atomically in Redis BEFORE comparing."""
        sess = await self.fsm.get_session(session_id)
        iid = sess.get("interaction_id")

        clean_otp = re.sub(r"\s+", "", str(otp_input or ""))
        if not re.fullmatch(r"[0-9]{6}", clean_otp):
            raise InvalidPayloadError("OTP must be a 6-digit numeric code.", interaction_id=iid)

        sk, ok = self.fsm.sess_key(session_id), self.fsm.otp_key(session_id)
        res = _decode(
            await self.fsm._guard(self.fsm.redis.eval(OTP_RESERVE_LUA, 2, ok, sk, MAX_OTP_ATTEMPTS))
        )
        status = res[0]
        if status == "LOCKED":
            raise AuthLockedError(
                "Authentication locked after 3 failed OTP attempts. Connecting you to human verification support.",
                details={"attempts_remaining": 0, "auto_escalate": True},
                interaction_id=iid,
            )
        if status in ("NO_CHALLENGE", "EXPIRED"):
            raise InvalidOTPError(
                "OTP has expired or was not initiated. Please request a new OTP.",
                details={"attempts_remaining": 0},
                interaction_id=iid,
            )

        used = int(res[1])
        otp_hmac, salt_hex, cif_id, first_name = res[2], res[3], res[4], res[5] or "Customer"
        computed = self._compute_hmac(clean_otp, bytes.fromhex(salt_hex))
        if hmac.compare_digest(computed, otp_hmac):
            verified_at = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
            won = int(
                await self.fsm._guard(
                    self.fsm.redis.eval(OTP_FINALIZE_LUA, 2, ok, sk, cif_id, first_name, verified_at)
                )
            )
            if won != 1:  # challenge was locked/consumed concurrently — correct code no longer valid
                raise AuthLockedError(
                    "Authentication could not be completed. Connecting you to human verification support.",
                    details={"attempts_remaining": 0, "auto_escalate": True},
                    interaction_id=iid,
                )
            return {
                "verified": True,
                "state": SessionState.AUTH_VERIFIED.value,
                "cif_masked": mask_cif(cif_id),
                "customer_display_name": first_name,
                "integration_mode": "SIMULATED_MOCK_BANK",
                "verified_at": verified_at,
            }

        locked = int(
            await self.fsm._guard(self.fsm.redis.eval(OTP_LOCK_IF_EXHAUSTED_LUA, 2, ok, sk, MAX_OTP_ATTEMPTS))
        )
        if locked:
            raise AuthLockedError(
                "Authentication locked after 3 failed OTP attempts. Connecting you to human verification support.",
                details={"attempts_remaining": 0, "auto_escalate": True},
                interaction_id=iid,
            )
        raise InvalidOTPError(
            "Invalid OTP. Please try again using the secure keypad.",
            details={"attempts_remaining": MAX_OTP_ATTEMPTS - used},
            interaction_id=iid,
        )
