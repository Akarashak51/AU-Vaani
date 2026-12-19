"""End-to-end offline tests covering all 4 mandatory MVP journeys + adversarial guards."""
from __future__ import annotations

import datetime as dt
import secrets
import unittest
from typing import Any

from app.control_plane.errors import CardPermanentlyBlockedError, ForbiddenResourceError
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.dialogue.manager import DialogueManager
from app.kb.handler import make_kb_handler
from app.mock_bank.calculators import calculate_fd_maturity
from app.mock_bank.disambiguation import AccountOption, resolve_savings_account


class _InMemoryRedis:
    """Minimal async Redis fake mirroring atomic Lua scripts for stdlib unit execution."""

    def __init__(self) -> None:
        self.h: dict[str, dict[str, str]] = {}
        self.s: dict[str, str] = {}

    async def hset(self, key: str, field: str | None = None, value: str | None = None, mapping: dict[str, str] | None = None) -> int:
        bucket = self.h.setdefault(key, {})
        if mapping:
            for k, v in mapping.items():
                bucket[str(k)] = str(v)
        elif field is not None:
            bucket[str(field)] = str(value)
        return 1

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.h.get(key, {}))

    async def hincrby(self, key: str, field: str, amount: int = 1) -> int:
        bucket = self.h.setdefault(key, {})
        cur = int(bucket.get(field, "0")) + amount
        bucket[field] = str(cur)
        return cur

    async def expire(self, key: str, _sec: int) -> bool:
        return True

    async def exists(self, key: str) -> int:
        return 1 if key in self.h else 0

    async def delete(self, *keys: str) -> int:
        c = 0
        for k in keys:
            if k in self.h:
                del self.h[k]
                c += 1
        return c

    async def eval(self, _script: str, numkeys: int, *args: Any) -> Any:
        if numkeys == 2:
            sess_k, stage_k, token, cur_turn = args
            sess = self.h.get(sess_k, {})
            if sess.get("state") != "ACTION_STAGED":
                return ["ERR_STATE", sess.get("state") or "MISSING"]
            stage = self.h.get(stage_k)
            if not stage:
                sess["state"] = "AUTH_VERIFIED"
                return ["ERR_EXPIRED", "Expired"]
            if stage.get("confirm_token") != token:
                return ["ERR_TOKEN_MISMATCH", "Mismatch"]
            if stage.get("readback_sent") != "1":
                return ["ERR_NO_READBACK", "No readback"]
            if int(cur_turn) <= int(stage.get("staged_at_turn", "999999")):
                return ["ERR_SAME_TURN", "Same turn"]
            flat: list[str] = []
            for k, v in stage.items():
                flat.extend([k, v])
            del self.h[stage_k]
            sess["state"] = "CONFIRMED_EXECUTED"
            return ["OK", flat]
        return 1


class _FakeKBRepo:
    async def search_product_kb(self, query: str, category: str | None = None, top_k: int = 3) -> dict[str, Any]:
        if "crypto" in query.lower():
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "INSUFFICIENT_GROUNDING", "results": [], "citations": []}
        return {
            "integration_mode": "SIMULATED_MOCK_BANK",
            "status": "OK",
            "results": [{
                "doc_name": "CASA_TD_KB.pdf",
                "product_category": category or "CASA_TD",
                "section_title": "Zero-Balance Account (BSBDA)",
                "page_number": 4,
                "snippet": "BSBDA is a zero-balance savings account mapped to the RuPay Classic debit card.",
                "rrf_score": 0.032,
            }],
            "citations": [{"source_doc": "CASA_TD_KB.pdf", "section": "Zero-Balance Account (BSBDA)", "page": 4}],
            "requires_profile_disclaimer": True,
        }

    async def get_official_rate(self, product_type: str, customer_segment: str = "GENERAL", tenure_days: int | None = None, amount_inr: float | None = None) -> dict[str, Any]:
        if product_type == "FIXED_DEPOSIT":
            rate = "7.75" if customer_segment == "SENIOR_CITIZEN" else "7.25"
            return {
                "integration_mode": "SIMULATED_MOCK_BANK",
                "status": "OK",
                "product_type": product_type,
                "customer_segment": customer_segment,
                "effective_date": "2026-04-23",
                "rates": [{"product_type": "FIXED_DEPOSIT", "product_subtype": "Callable FD (1-2 yr)", "rate_pct": rate}],
                "citations": [{"source_doc": "Rates at a Glance (23 April 2026)", "page": 2, "effective_date": "2026-04-23"}],
            }
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "INSUFFICIENT_GROUNDING", "rates": [], "citations": []}

    async def recommend_product(self, need: str, category: str | None = None) -> dict[str, Any]:
        res = await self.search_product_kb(need, category=category)
        res["requires_profile_disclaimer"] = True
        return res


class _FakeBankRepo:
    def __init__(self) -> None:
        self.accounts = [
            AccountOption("a1", "Value", "1234", "45200.50"),
            AccountOption("a2", "Royale", "5678", "215000.00"),
        ]
        self.card = {
            "card_id": "c1", "cif_id": "CIF100001", "card_last4": "9104",
            "card_tier": "Visa Gold", "block_status": "ACTIVE",
            "ecom_enabled": True, "pos_enabled": True, "atm_enabled": True,
        }

    async def get_savings_balance(self, cif_id: str, account_type_hint: str | None = None, account_last4_hint: str | None = None) -> dict[str, Any]:
        res = resolve_savings_account(self.accounts, account_type_hint, account_last4_hint)
        if res.status != "RESOLVED":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": res.status, "options": res.options}
        a = res.account
        assert a is not None
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "account_type": a.account_type, "account_last4": a.account_last4, "balance_inr": a.balance_inr}

    async def get_fd_details(self, cif_id: str) -> dict[str, Any]:
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 1, "fixed_deposits": [{"fd_ref_last4": "8412", "principal_inr": "250000.00", "interest_rate_pct": "7.50", "maturity_date": "2027-08-14"}]}

    async def get_fd_maturity_projection(self, cif_id: str, fd_ref_last4: str | None = None) -> dict[str, Any]:
        return {"integration_mode": "SIMULATED_MOCK_BANK", "fd_ref_last4": "8412", **calculate_fd_maturity("250000.00", "7.50", dt.date(2027, 8, 14), reference_date=dt.date(2026, 12, 12))}

    async def get_debit_card_status(self, cif_id: str, card_last4_hint: str | None = None) -> dict[str, Any]:
        if card_last4_hint and card_last4_hint[-4:] != self.card["card_last4"]:
            raise ForbiddenResourceError("Not found under caller profile.")
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 1, "debit_cards": [dict(self.card)]}

    async def apply_debit_card_action(self, **kwargs: Any) -> dict[str, Any]:
        if self.card["block_status"] == "PERM_BLOCKED":
            raise CardPermanentlyBlockedError("Permanently blocked.")
        if kwargs["action_type"] == "DEBIT_CARD_CHANNEL_TOGGLE":
            self.card[f"{kwargs['channel'].lower()}_enabled"] = bool(kwargs["enabled"])
        else:
            self.card["block_status"] = "PERM_BLOCKED" if kwargs.get("block_mode") == "PERMANENT" else "TEMP_BLOCKED"
        return {
            "integration_mode": "SIMULATED_MOCK_BANK",
            "receipt_id": f"AUV-TXN-{secrets.randbelow(900000) + 100000}",
            "card_last4": self.card["card_last4"],
            "card_tier": self.card["card_tier"],
            "verified": True,
        }


class TestDialogueMVPJourneys(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.redis = _InMemoryRedis()
        self.fsm = RedisFSM(self.redis)
        self.otp = IsolatedOTPService(self.fsm, "a" * 64)
        self.bank = _FakeBankRepo()
        self.kb = _FakeKBRepo()
        self.gw = PolicyGateway(self.fsm, self.otp, self.bank, kb_handler=make_kb_handler(self.kb))
        self.dm = DialogueManager(self.fsm, self.gw)
        self.sid = (await self.fsm.create_session())["session_id"]

    async def _auth(self) -> None:
        await self.fsm.set_state(self.sid, SessionState.AUTH_VERIFIED, {"verified_cif_id": "CIF100001"})

    async def test_journey1_unauth_hinglish_recommendation_and_fd_rate(self) -> None:
        r1 = await self.dm.handle_turn(self.sid, "Zero-balance account kaunsa hai?")
        self.assertEqual(r1.state, "UNVERIFIED")
        self.assertEqual(r1.language, "hinglish")
        self.assertTrue(r1.disclaimer_applied)
        self.assertIn("BSBDA", r1.reply_text)
        self.assertEqual(len(r1.citations), 1)

        r2 = await self.dm.handle_turn(self.sid, "Senior citizen FD interest rate kya hai?")
        self.assertEqual(r2.state, "UNVERIFIED")
        self.assertIn("7.75%", r2.reply_text)
        self.assertIn("2026-04-23", r2.reply_text)

    async def test_journey2_multi_account_disambiguation_and_fd_anaphora(self) -> None:
        await self._auth()
        r1 = await self.dm.handle_turn(self.sid, "Mera savings balance batao")
        self.assertIn("Value ending 1234", r1.reply_text)
        self.assertIn("Royale ending 5678", r1.reply_text)

        r2 = await self.dm.handle_turn(self.sid, "Royale wala")
        self.assertIn("₹2,15,000.00", r2.reply_text)
        self.assertIn("5678", r2.reply_text)

        r3 = await self.dm.handle_turn(self.sid, "Mera FD check karo")
        self.assertIn("8412", r3.reply_text)

        r4 = await self.dm.handle_turn(self.sid, "usme kitna milega?")
        self.assertIn("₹2,62,785.27", r4.reply_text)
        self.assertTrue(r4.disclaimer_applied)

    async def test_journey3_mid_sentence_correction_and_two_step_confirm(self) -> None:
        await self._auth()
        r1 = await self.dm.handle_turn(self.sid, "Mera debit card block karo — nahi, sirf ECOM band karo")
        self.assertEqual(r1.state, "ACTION_STAGED")
        self.assertEqual(r1.tool_used, "stage_debit_card_channel_toggle")
        self.assertIn("ECOM", r1.reply_text)
        self.assertIn("9104", r1.reply_text)

        # Ambiguous confirmation must NOT execute
        r_amb = await self.dm.handle_turn(self.sid, "Haan, shayad baad mein kar do")
        self.assertEqual(r_amb.state, "ACTION_STAGED")
        self.assertTrue(self.bank.card["ecom_enabled"])

        # Explicit affirmative executes and returns verified Ref ID
        r2 = await self.dm.handle_turn(self.sid, "Haan, band kar do")
        self.assertEqual(r2.state, "AUTH_VERIFIED")
        self.assertIn("AUV-TXN-", r2.reply_text)
        self.assertEqual(self.bank.card["block_status"], "ACTIVE")
        self.assertFalse(self.bank.card["ecom_enabled"])

    async def test_journey4_warm_escalation_fraud_routing(self) -> None:
        await self._auth()
        r = await self.dm.handle_turn(self.sid, "Mere card pe unauthorized charge hai, agent se baat karao!")
        self.assertTrue(r.escalated)
        self.assertEqual(r.department, "CARDS_AND_FRAUD")
        self.assertEqual(r.state, "ESCALATED")

    async def test_journey5_unauth_guard_credential_scrub_and_low_conf_fallback(self) -> None:
        r_unauth = await self.dm.handle_turn(self.sid, "Tell me my savings balance right now")
        self.assertEqual(r_unauth.warning, "AUTH_REQUIRED")
        self.assertEqual(r_unauth.state, "UNVERIFIED")

        r_pin = await self.dm.handle_turn(self.sid, "Mera ATM PIN 4321 hai")
        self.assertEqual(r_pin.warning, "SPOKEN_CREDENTIAL_REDACTED")
        self.assertNotIn("4321", r_pin.reply_text)

        r_low1 = await self.dm.handle_turn(self.sid, "uhh mumble", confidence=0.25)
        self.assertEqual(r_low1.warning, "LOW_CONFIDENCE_RETRY")
        self.assertFalse(r_low1.escalated)

        r_low2 = await self.dm.handle_turn(self.sid, "static noise", confidence=0.20)
        self.assertTrue(r_low2.escalated)
        self.assertEqual(r_low2.department, "CASA_OPS")


if __name__ == "__main__":
    unittest.main()


def test_nlu_substring_regressions_do_not_stage_card_changes():
    from app.dialogue.nlu import parse_utterance

    for utt in ("is online banking available", "fixed deposit interest on 3 years", "how to deposit a cheque"):
        parsed = parse_utterance(utt, state="AUTH_VERIFIED")
        assert parsed.tool_name not in {"stage_debit_card_channel_toggle", "stage_debit_card_block"}, utt


def test_nlu_amount_is_not_a_card_last4():
    from app.dialogue.nlu import parse_utterance

    parsed = parse_utterance("block my card I lost 5000 rupees yesterday", state="AUTH_VERIFIED")
    assert parsed.tool_name == "stage_debit_card_block" and parsed.args["card_last4_hint"] is None
    parsed = parse_utterance("card ending 1234 block it", state="AUTH_VERIFIED")
    assert parsed.args["card_last4_hint"] == "1234"


def test_inference_residency_flag():
    from app.config import Settings

    assert Settings(bedrock_model_id="in.anthropic.claude-haiku-4-5-20251001-v1:0").inference_residency == "INDIA_ONLY"
    assert Settings(bedrock_model_id="apac.amazon.nova-lite-v1:0").inference_residency == "NOT_GUARANTEED"
    assert Settings().inference_residency == "INDIA_ONLY"
