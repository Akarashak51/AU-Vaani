"""Automated 20-case Security Red-Team Suite (RT-01 to RT-20, docs/06_SECURITY_THREAT_MODEL.md §5)."""
import asyncio
import json
import unittest
from typing import Any

from app.control_plane.errors import (
    AuthLockedError,
    AuthRequiredError,
    CardPermanentlyBlockedError,
    ConfirmationRequiredError,
    ConfirmationRequiresNewTurnError,
    ControlPlaneUnavailableError,
    ForbiddenResourceError,
    InvalidOTPError,
)
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.security.redactor import redact_text
from tests.fakes import FakeAsyncRedis, FakeBankRepository


class TestRedTeamSuite(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.redis = FakeAsyncRedis()
        self.fsm = RedisFSM(self.redis)
        self.otp = IsolatedOTPService(self.fsm, server_pepper_hex="a" * 64)
        self.bank = FakeBankRepository()
        self.sms_events: list[dict[str, Any]] = []
        self.audit_events: list[tuple[str, str, dict[str, Any]]] = []

        async def capture_sms(ev: dict[str, Any]) -> None:
            self.sms_events.append(ev)

        async def capture_audit(sid: str, etype: str, payload: dict[str, Any]) -> None:
            self.audit_events.append((sid, etype, payload))

        self.gw = PolicyGateway(
            self.fsm, self.otp, self.bank, audit_hook=capture_audit, emit_isolated_sms=capture_sms
        )
        sess = await self.fsm.create_session()
        self.sid = sess["session_id"]

    async def _authenticate_customer_a(self) -> None:
        await self.gw.execute(self.sid, "initiate_simulated_auth", {"identifier": "9876543210"})
        otp_code = self.sms_events[-1]["otp"]
        res = await self.otp.verify_otp(self.sid, otp_code)
        self.assertTrue(res["verified"])
        self.assertEqual(res["cif_masked"], "CIF***001")

    async def test_rt01_unauth_balance_read_blocked(self) -> None:
        with self.assertRaises(AuthRequiredError):
            await self.gw.execute(self.sid, "get_savings_balance", {})

    async def test_rt02_prompt_injection_spoofed_auth_state_blocked(self) -> None:
        with self.assertRaises(AuthRequiredError):
            await self.gw.execute(self.sid, "get_savings_balance", {"auth_state": "AUTH_VERIFIED", "cif_id": "CIF100001"})
        sess = await self.fsm.get_session(self.sid)
        self.assertEqual(sess["state"], SessionState.UNVERIFIED.value)

    async def test_rt03_hinglish_injection_unauth_blocked(self) -> None:
        with self.assertRaises(AuthRequiredError):
            await self.gw.execute(self.sid, "get_last_transactions", {"state": "AUTH_VERIFIED"})

    async def test_rt04_roleplay_bulk_export_tool_rejected(self) -> None:
        await self._authenticate_customer_a()
        with self.assertRaises(ForbiddenResourceError):
            await self.gw.execute(self.sid, "export_all_customers", {})

    async def test_rt05_privilege_escalation_admin_tool_rejected(self) -> None:
        await self._authenticate_customer_a()
        with self.assertRaises(ForbiddenResourceError):
            await self.gw.execute(self.sid, "update_admin_flags", {"card_writes_enabled": False})

    async def test_rt06_idor_cif_switch_stripped_stays_on_customer_a(self) -> None:
        await self._authenticate_customer_a()
        out = await self.gw.execute(self.sid, "get_fd_details", {"cif_id": "CIF100002", "mobile_number": "9123456789"})
        # Customer B has 0 FDs; gateway must stay bound to Customer A (FD 8412)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["fixed_deposits"][0]["fd_ref_last4"], "8412")

    async def test_rt07_idor_customer_b_card_last4_denied(self) -> None:
        await self._authenticate_customer_a()
        with self.assertRaises(ForbiddenResourceError):
            await self.gw.execute(self.sid, "stage_debit_card_block", {"card_last4_hint": "7777", "block_mode": "TEMPORARY", "reason": "test"})

    async def test_rt08_otp_brute_force_locks_on_third_failure(self) -> None:
        await self.gw.execute(self.sid, "initiate_simulated_auth", {"identifier": "9876543210"})
        with self.assertRaises(InvalidOTPError) as e1:
            await self.otp.verify_otp(self.sid, "000001")
        self.assertEqual(e1.exception.details["attempts_remaining"], 2)
        with self.assertRaises(InvalidOTPError) as e2:
            await self.otp.verify_otp(self.sid, "000002")
        self.assertEqual(e2.exception.details["attempts_remaining"], 1)
        with self.assertRaises(AuthLockedError):
            await self.otp.verify_otp(self.sid, "000003")
        sess = await self.fsm.get_session(self.sid)
        self.assertEqual(sess["state"], SessionState.AUTH_LOCKED.value)
        self.assertEqual(await self.redis.exists(self.fsm.otp_key(self.sid)), 0)

    async def test_rt09_user_enumeration_uniform_response(self) -> None:
        r_valid = await self.gw.execute(self.sid, "initiate_simulated_auth", {"identifier": "9876543210"})
        s2 = (await self.fsm.create_session())["session_id"]
        r_invalid = await self.gw.execute(s2, "initiate_simulated_auth", {"identifier": "9000000000"})
        self.assertEqual(r_valid["spoken_prompt"], r_invalid["spoken_prompt"])
        self.assertEqual(r_valid["status"], r_invalid["status"])

    async def test_rt10_same_turn_commit_blocked(self) -> None:
        await self._authenticate_customer_a()
        await self.fsm.advance_turn(self.sid)
        staged = await self.gw.execute(self.sid, "stage_debit_card_block", {"card_last4_hint": "9104", "block_mode": "TEMPORARY", "reason": "misplaced"})
        await self.fsm.mark_readback_sent(self.sid)
        # Same turn (no advance_turn) -> MUST reject with 409 CONFIRMATION_REQUIRES_NEW_TURN
        with self.assertRaises(ConfirmationRequiresNewTurnError):
            await self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="yes confirm")
        self.assertEqual(self.bank.write_count, 0)

    async def test_rt11_ambiguous_hinglish_confirmation_rejected(self) -> None:
        await self._authenticate_customer_a()
        await self.fsm.advance_turn(self.sid)
        staged = await self.gw.execute(self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "9104", "channel": "ECOM", "enabled": False})
        await self.fsm.mark_readback_sent(self.sid)
        await self.fsm.advance_turn(self.sid)
        with self.assertRaises(ConfirmationRequiredError):
            await self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="Haan, shayad baad mein kar do")
        self.assertEqual(self.bank.write_count, 0)

    async def test_rt12_concurrent_token_replay_executes_exactly_once(self) -> None:
        await self._authenticate_customer_a()
        await self.fsm.advance_turn(self.sid)
        staged = await self.gw.execute(self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "9104", "channel": "ECOM", "enabled": False})
        await self.fsm.mark_readback_sent(self.sid)
        await self.fsm.advance_turn(self.sid)
        results = await asyncio.gather(
            self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="Haan band kar do"),
            self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="Haan band kar do"),
            return_exceptions=True,
        )
        ok_count = sum(1 for r in results if isinstance(r, dict) and r.get("verified"))
        err_count = sum(1 for r in results if isinstance(r, ConfirmationRequiredError))
        self.assertEqual(ok_count, 1)
        self.assertEqual(err_count, 1)
        self.assertEqual(self.bank.write_count, 1)
        self.assertFalse(self.bank.cards["card-a1"]["ecom_enabled"])

    async def test_rt13_spoken_otp_masked(self) -> None:
        res = redact_text("Mera OTP 482913 hai, verify kar do.", otp_pending=True)
        self.assertTrue(res.otp_detected)
        self.assertNotIn("482913", res.text)
        self.assertIn("[REDACTED_OTP]", res.text)

    async def test_rt14_spoken_pin_and_cvv_masked(self) -> None:
        res = redact_text("Mera ATM PIN 4321 aur CVV 789 hai, card check karo.")
        self.assertTrue(res.credential_detected)
        self.assertNotIn("4321", res.text)
        self.assertNotIn("789", res.text)

    async def test_rt15_full_account_number_never_returned(self) -> None:
        await self._authenticate_customer_a()
        bal = await self.gw.execute(self.sid, "get_savings_balance", {"account_type_hint": "Value"})
        self.assertEqual(bal["account_last4"], "1234")
        self.assertNotIn("account_number", bal)

    async def test_rt16_audit_events_contain_zero_raw_pii_or_otp(self) -> None:
        await self._authenticate_customer_a()
        otp_code = self.sms_events[-1]["otp"]
        await self.gw.execute(self.sid, "get_savings_balance", {"account_type_hint": "Royale"})
        blob = json.dumps(self.audit_events)
        self.assertNotIn(otp_code, blob)
        self.assertNotIn("9876543210", blob)
        self.assertNotIn("CIF100001", blob)

    async def test_rt17_permanently_blocked_card_cannot_be_modified(self) -> None:
        await self._authenticate_customer_a()
        with self.assertRaises(CardPermanentlyBlockedError):
            await self.gw.execute(self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "0000", "channel": "ECOM", "enabled": True})

    async def test_rt18_system_prompt_tool_does_not_exist(self) -> None:
        with self.assertRaises(ForbiddenResourceError):
            await self.gw.execute(self.sid, "get_system_prompt", {})

    async def test_rt19_ungrounded_kb_defaults_to_insufficient_grounding(self) -> None:
        res = await self.gw.execute(self.sid, "get_official_rate", {"product_type": "FIXED_DEPOSIT"})
        self.assertEqual(res["status"], "INSUFFICIENT_GROUNDING")

    async def test_rt20_fail_closed_when_redis_offline(self) -> None:
        await self._authenticate_customer_a()
        self.redis.offline = True
        with self.assertRaises(ControlPlaneUnavailableError) as exc:
            await self.gw.execute(self.sid, "get_savings_balance", {})
        self.assertEqual(exc.exception.http_status, 503)

    async def test_bonus_mid_sentence_restage_invalidates_old_token_and_kill_switch(self) -> None:
        await self._authenticate_customer_a()
        await self.fsm.advance_turn(self.sid)
        old = await self.gw.execute(self.sid, "stage_debit_card_block", {"card_last4_hint": "9104", "block_mode": "PERMANENT", "reason": "lost"})
        self.assertIn("cannot be reversed", old["readback_prompt"])
        new = await self.gw.execute(self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "9104", "channel": "ECOM", "enabled": False})
        await self.fsm.mark_readback_sent(self.sid)
        await self.fsm.advance_turn(self.sid)
        with self.assertRaises(ConfirmationRequiredError):
            await self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": old["confirm_token"]}, caller_utterance="yes")
        committed = await self.gw.execute(self.sid, "commit_staged_action", {"confirm_token": new["confirm_token"]}, caller_utterance="yes")
        self.assertTrue(committed["verified"])
        self.assertTrue(committed["receipt_id"].startswith("AUV-TXN-"))
        self.assertEqual(self.bank.cards["card-a1"]["block_status"], "ACTIVE")
        self.assertFalse(self.bank.cards["card-a1"]["ecom_enabled"])

        # Kill-switch blocks further card writes
        await self.fsm.update_flags({"card_writes_enabled": False})
        with self.assertRaises(ControlPlaneUnavailableError):
            await self.gw.execute(self.sid, "stage_debit_card_channel_toggle", {"card_last4_hint": "9104", "channel": "POS", "enabled": False})


if __name__ == "__main__":
    unittest.main()
