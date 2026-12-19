"""Regression tests for the Step 3 verification findings (all run the REAL Lua scripts via fakeredis)."""
import asyncio
import unittest
from collections import Counter
from typing import Any

import httpx
import pytest

from app.api.deps import get_redis
from app.config import Settings
from app.control_plane import errors as E
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import MAX_OTP_ATTEMPTS, IsolatedOTPService
from app.main import app
from app.security.confirmation import evaluate_confirmation
from tests.fakes import FakeAsyncRedis, FakeBankRepository

NEGATED = [
    "don't do it", "don’t confirm", "dont block it", "I won't confirm, go ahead", "never, do it",
    "yes but don't", "na na kar do", "isn't right, confirm", "cannot confirm yes", "do not do it",
    "yes, wait", "haan nahi", "cancel it, yes", "बंद मत करो हाँ",
]
AFFIRMATIVE = [
    "yes", "yes confirm", "Yes, please proceed.", "go ahead", "haan band kar do", "ji haan kar do",
    "हाँ कर दो", "bilkul", "yeah do it", "confirmed",
]


class TestConfirmationNegation(unittest.TestCase):
    def test_negations_never_confirm(self) -> None:
        wrong = [u for u in NEGATED if evaluate_confirmation(u).confirmed]
        self.assertEqual(wrong, [])

    def test_genuine_affirmatives_still_confirm(self) -> None:
        wrong = [u for u in AFFIRMATIVE if not evaluate_confirmation(u).confirmed]
        self.assertEqual(wrong, [])


class _Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.redis = FakeAsyncRedis()
        self.fsm = RedisFSM(self.redis)
        self.otp = IsolatedOTPService(self.fsm, server_pepper_hex="a" * 64)
        self.bank = FakeBankRepository()
        self.sms: list[dict[str, Any]] = []

        async def cap(ev: dict[str, Any]) -> None:
            self.sms.append(ev)

        self.gw = PolicyGateway(self.fsm, self.otp, self.bank, emit_isolated_sms=cap)
        self.sid = (await self.fsm.create_session())["session_id"]

    async def _auth(self) -> None:
        await self.gw.execute(self.sid, "initiate_simulated_auth", {"identifier": "9876543210"})
        await self.otp.verify_otp(self.sid, self.sms[-1]["otp"])

    async def _try_verify(self, sid: str, code: str) -> str:
        try:
            await self.otp.verify_otp(sid, code)
            return "OK"
        except E.InvalidOTPError:
            return "invalid"
        except E.AuthLockedError:
            return "locked"


class TestOtpAtomicity(_Base):
    async def test_parallel_burst_cannot_test_more_than_max_codes_and_cannot_unlock(self) -> None:
        await self.otp.initiate_auth(self.sid, "9876543210", self.bank.find_customer_by_identifier, self._cap)
        real = self.sms[-1]["otp"]
        window = [f"{(int(real) + k) % 1_000_000:06d}" for k in range(-150, 150)]
        results = Counter(await asyncio.gather(*[self._try_verify(self.sid, c) for c in window]))
        sess = await self.fsm.get_session(self.sid)
        # At most MAX_OTP_ATTEMPTS codes were ever compared; state is never AUTH_VERIFIED after a lock.
        self.assertLessEqual(results["OK"] + results["invalid"], MAX_OTP_ATTEMPTS)
        if results["OK"] == 0:
            self.assertEqual(sess["state"], SessionState.AUTH_LOCKED.value)
        else:
            self.assertEqual(sess["state"], SessionState.AUTH_VERIFIED.value)

    async def _cap(self, ev: dict[str, Any]) -> None:
        self.sms.append(ev)

    async def test_reinitiate_does_not_reset_attempts(self) -> None:
        wrong_count = 0
        for _ in range(6):
            try:
                await self.otp.initiate_auth(self.sid, "9876543210", self.bank.find_customer_by_identifier, self._cap)
            except E.AuthLockedError:
                break
            bad = "000000" if self.sms[-1]["otp"] != "000000" else "000001"
            if await self._try_verify(self.sid, bad) == "invalid":
                wrong_count += 1
        self.assertLessEqual(wrong_count, MAX_OTP_ATTEMPTS)
        self.assertEqual((await self.fsm.get_session(self.sid))["state"], SessionState.AUTH_LOCKED.value)

    async def test_identifier_budget_across_sessions_is_silent(self) -> None:
        issued = 0
        for _ in range(8):
            sid = (await self.fsm.create_session())["session_id"]
            before = len(self.sms)
            res = await self.otp.initiate_auth(sid, "9876543210", self.bank.find_customer_by_identifier, self._cap)
            self.assertEqual(res["status"], "OTP_CHALLENGE_ISSUED")  # uniform response, no enumeration signal
            issued += len(self.sms) - before
        self.assertLessEqual(issued, 5)


class TestGatewayHardening(_Base):
    async def test_kill_switch_rechecked_at_commit(self) -> None:
        await self._auth()
        await self.fsm.advance_turn(self.sid)
        staged = await self.gw.execute(
            self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "9104", "channel": "ECOM", "enabled": False}
        )
        await self.fsm.mark_readback_sent(self.sid)
        await self.fsm.advance_turn(self.sid)
        await self.fsm.update_flags({"card_writes_enabled": False})
        with self.assertRaises(E.ControlPlaneUnavailableError):
            await self.gw.execute(
                self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="yes confirm"
            )
        self.assertEqual(self.bank.write_count, 0)
        self.assertTrue(self.bank.cards["card-a1"]["ecom_enabled"])

    async def test_negated_confirmation_blocks_commit(self) -> None:
        await self._auth()
        await self.fsm.advance_turn(self.sid)
        staged = await self.gw.execute(self.sid, "stage_debit_card_block", {"card_last4_hint": "9104", "block_mode": "TEMPORARY"})
        await self.fsm.mark_readback_sent(self.sid)
        await self.fsm.advance_turn(self.sid)
        with self.assertRaises(E.ConfirmationRequiredError):
            await self.gw.execute(
                self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="don't do it"
            )
        self.assertEqual(self.bank.write_count, 0)

    async def test_bad_limit_is_validation_error_not_500(self) -> None:
        await self._auth()
        with self.assertRaises(E.InvalidPayloadError):
            await self.gw.execute(self.sid, "get_last_transactions", {"limit": "abc"})

    async def test_unknown_department_rejected(self) -> None:
        await self._auth()
        with self.assertRaises(E.InvalidPayloadError):
            await self.gw.execute(self.sid, "escalate_to_human", {"department": "'; DROP TABLE x;--"})
        # State must remain AUTH_VERIFIED (not prematurely flipped to ESCALATED)
        sess = await self.fsm.get_session(self.sid)
        self.assertEqual(sess["state"], SessionState.AUTH_VERIFIED.value)

    async def test_unknown_department_preserves_staged_action(self) -> None:
        await self._auth()
        await self.fsm.advance_turn(self.sid)
        await self.gw.execute(
            self.sid,
            "stage_debit_card_channel_toggle",
            {"card_last4_hint": "9104", "channel": "ECOM", "enabled": False},
        )
        with self.assertRaises(E.InvalidPayloadError):
            await self.gw.execute(self.sid, "escalate_to_human", {"department": "BILLING"})
        sess = await self.fsm.get_session(self.sid)
        self.assertEqual(sess["state"], SessionState.ACTION_STAGED.value)
        self.assertEqual(await self.redis.exists(self.fsm.stage_key(self.sid)), 1)

    async def test_valid_department_accepted_and_normalised(self) -> None:
        await self._auth()
        out = await self.gw.execute(self.sid, "escalate_to_human", {"department": "cards_and_fraud", "reason": "FRAUD"})
        self.assertEqual(out["department"], "CARDS_AND_FRAUD")


class TestRestAuthAndSecrets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.redis = FakeAsyncRedis()

        async def _redis():
            yield self.redis

        app.dependency_overrides[get_redis] = _redis
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    async def asyncTearDown(self) -> None:
        app.dependency_overrides.clear()
        await self.client.aclose()

    async def test_session_endpoints_require_token(self) -> None:
        created = (await self.client.post("/api/v1/sessions", json={})).json()
        sid, tok = created["session_id"], created["ws_token"]
        self.assertEqual((await self.client.get(f"/api/v1/sessions/{sid}")).status_code, 403)
        self.assertEqual((await self.client.get(f"/api/v1/sessions/{sid}", headers={"X-Session-Token": "x" * 64})).status_code, 403)
        self.assertEqual((await self.client.get("/api/v1/sessions/sess_doesnotexist", headers={"X-Session-Token": tok})).status_code, 403)
        ok = await self.client.get(f"/api/v1/sessions/{sid}", headers={"X-Session-Token": tok})
        self.assertEqual(ok.status_code, 200)
        r = await self.client.post(f"/api/v1/sessions/{sid}/auth/verify-otp", json={"otp": "123456"})
        self.assertEqual(r.status_code, 403)  # no token
        self.assertEqual((await self.client.post(f"/api/v1/sessions/{sid}/end")).status_code, 403)
        self.assertEqual((await self.client.post(f"/api/v1/sessions/{sid}/end", headers={"Authorization": f"Bearer {tok}"})).status_code, 200)

    async def test_admin_token_non_ascii_does_not_500(self) -> None:
        r = await self.client.patch("/api/v1/admin/flags", json={}, headers={"Authorization": "Bearer café".encode()})
        self.assertEqual(r.status_code, 403)


def test_default_secrets_rejected_outside_local() -> None:
    with pytest.raises(ValueError):
        Settings(app_env="production")
    Settings(app_env="local")  # fine
    Settings(
        app_env="production", ws_jwt_secret="x" * 32, demo_admin_token="a" * 24,
        demo_supervisor_token="b" * 24, server_pepper_hex="ab" * 32,
    )
