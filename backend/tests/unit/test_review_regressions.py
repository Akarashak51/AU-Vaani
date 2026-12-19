"""Regression tests covering every critical issue found in the v1.0.0 review."""
from __future__ import annotations

import unittest
from typing import Any

from app.control_plane.errors import CardPermanentlyBlockedError
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.dialogue.formatter import format_tool_response
from app.dialogue.manager import DialogueManager
from app.dialogue.nlu import parse_utterance
from app.kb.embedder import build_or_tsquery, extract_keywords
from app.kb.handler import make_kb_handler
from app.mock_bank.disambiguation import AccountOption, resolve_savings_account


class _MemRedis:
    def __init__(self) -> None:
        self.h: dict[str, dict[str, str]] = {}
        self.kv: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str) -> bool:
        self.kv[key] = str(value)
        return True

    async def hset(self, key: str, field: str | None = None, value: str | None = None, mapping: dict[str, str] | None = None) -> int:
        b = self.h.setdefault(key, {})
        if mapping:
            for k, v in mapping.items():
                b[str(k)] = str(v)
        elif field is not None:
            b[str(field)] = str(value)
        return 1

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.h.get(key, {}))

    async def hincrby(self, key: str, field: str, amount: int = 1) -> int:
        b = self.h.setdefault(key, {})
        v = int(b.get(field, "0")) + amount
        b[field] = str(v)
        return v

    async def expire(self, _k: str, _s: int) -> bool:
        return True

    async def exists(self, key: str) -> int:
        return 1 if key in self.h or key in self.kv else 0

    async def delete(self, *keys: str) -> int:
        c = 0
        for k in keys:
            if k in self.h:
                del self.h[k]
                c += 1
        return c

    async def eval(self, _script: str, numkeys: int, *args: Any) -> Any:
        if numkeys == 2:
            sk, stk, tok, turn = args
            sess = self.h.get(sk, {})
            if sess.get("state") != "ACTION_STAGED":
                return ["ERR_STATE", sess.get("state") or "MISSING"]
            st = self.h.get(stk)
            if not st or st.get("confirm_token") != tok:
                return ["ERR_TOKEN_MISMATCH", "Mismatch"]
            if st.get("readback_sent") != "1":
                return ["ERR_NO_READBACK", "No readback"]
            if int(turn) <= int(st.get("staged_at_turn", "999999")):
                return ["ERR_SAME_TURN", "Same turn"]
            flat: list[str] = []
            for k, v in st.items():
                flat.extend([k, v])
            del self.h[stk]
            sess["state"] = "CONFIRMED_EXECUTED"
            return ["OK", flat]
        return 1


class _RichFakeBank:
    def __init__(self, debit_status: str = "ACTIVE") -> None:
        self.accounts = [
            AccountOption("a1", "Digital", "0001", "946213.00"),
            AccountOption("a2", "Digital", "0002", "439895.00"),
        ]
        self.debit = {
            "card_id": "dc-1", "cif_id": "CIF100001", "card_last4": "3257",
            "card_tier": "RuPay Platinum", "block_status": debit_status,
            "ecom_enabled": False, "pos_enabled": True, "atm_enabled": False,
        }
        self.credit = {
            "credit_card_id": "cc-1", "cif_id": "CIF100001", "card_last4": "0106",
            "card_type": "Zenith+", "block_status": "ACTIVE",
            "outstanding_inr": "110785.00", "credit_limit_inr": "200000.00",
        }
        self.txns = [
            {"account_last4": "0001", "date": "2026-02-10", "description": "NEFT Transfer", "type": "DEBIT", "amount_inr": "43382.00"},
            {"account_last4": "0001", "date": "2026-01-30", "description": "Salary Credit", "type": "CREDIT", "amount_inr": "85000.00"},
        ]

    async def get_savings_balance(self, _cif: str, account_type_hint: str | None = None, account_last4_hint: str | None = None) -> dict[str, Any]:
        r = resolve_savings_account(self.accounts, account_type_hint, account_last4_hint)
        if r.status != "RESOLVED":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": r.status, "options": r.options}
        assert r.account is not None
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "account_type": r.account.account_type, "account_last4": r.account.account_last4, "balance_inr": r.account.balance_inr}

    async def list_all_savings_balances(self, _cif: str) -> dict[str, Any]:
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 2, "total_savings_inr": "1386108.00", "accounts": [{"account_type": a.account_type, "account_last4": a.account_last4, "balance_inr": a.balance_inr} for a in self.accounts]}

    async def get_last_transactions(self, _cif: str, account_type_hint: str | None = None, account_last4_hint: str | None = None, limit: int = 5) -> dict[str, Any]:
        r = resolve_savings_account(self.accounts, account_type_hint, account_last4_hint)
        if r.status != "RESOLVED":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": r.status, "options": r.options}
        assert r.account is not None
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "account_type": r.account.account_type, "account_last4": r.account.account_last4, "transactions": self.txns[:limit]}

    async def search_transactions(self, _cif: str, **kwargs: Any) -> dict[str, Any]:
        kw = (kwargs.get("keyword") or "").lower()
        found = [t for t in self.txns if not kw or kw in t["description"].lower()]
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "count": len(found), "total_amount_inr": "85000.00", "transactions": found}

    async def get_debit_card_status(self, _cif: str, _hint: str | None = None) -> dict[str, Any]:
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 1, "debit_cards": [dict(self.debit)]}

    async def get_credit_card_summary(self, _cif: str) -> dict[str, Any]:
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 1, "credit_cards": [dict(self.credit)]}

    async def apply_debit_card_action(self, **kwargs: Any) -> dict[str, Any]:
        if self.debit["block_status"] == "PERM_BLOCKED":
            raise CardPermanentlyBlockedError("Permanently blocked.")
        if kwargs["action_type"] == "DEBIT_CARD_UNBLOCK":
            self.debit["block_status"] = "ACTIVE"
        elif kwargs["action_type"] == "DEBIT_CARD_BLOCK":
            self.debit["block_status"] = "PERM_BLOCKED" if kwargs.get("block_mode") == "PERMANENT" else "TEMP_BLOCKED"
        return {"integration_mode": "SIMULATED_MOCK_BANK", "receipt_id": "AUV-TXN-555111", "card_last4": "3257", "verified": True}

    async def apply_credit_card_block(self, **kwargs: Any) -> dict[str, Any]:
        self.credit["block_status"] = "PERM_BLOCKED" if kwargs.get("block_mode") == "PERMANENT" else "TEMP_BLOCKED"
        return {"integration_mode": "SIMULATED_MOCK_BANK", "receipt_id": "AUV-TXN-666222", "card_kind": "CREDIT_CARD", "card_last4": "0106", "verified": True}


class TestUnsafeCardActionsAndNLU(unittest.TestCase):
    def test_five_unsafe_card_actions_fixed(self) -> None:
        p1 = parse_utterance("Don't block my card", state="AUTH_VERIFIED")
        self.assertIsNone(p1.tool_name)
        self.assertEqual(p1.direct_reply_key, "ACTION_NOT_TAKEN")

        p2 = parse_utterance("Card ko permanently block mat karna. Abhi sirf temporary block kar do, shayad ghar par hi ho.", state="AUTH_VERIFIED")
        self.assertEqual(p2.tool_name, "stage_debit_card_block")
        self.assertEqual(p2.args["block_mode"], "TEMPORARY")

        p3 = parse_utterance("मेरा credit card नहीं मिल रहा है। इसे तुरंत block कर दीजिए।", state="AUTH_VERIFIED")
        self.assertEqual(p3.tool_name, "stage_credit_card_block")

        p4_en = parse_utterance("My card was retained by an ATM. Please block it.", state="AUTH_VERIFIED")
        p4_hi = parse_utterance("मेरा card ATM में फँस गया है। इसे block कर दीजिए।", state="AUTH_VERIFIED")
        self.assertEqual(p4_en.tool_name, "stage_debit_card_block")
        self.assertEqual(p4_hi.tool_name, "stage_debit_card_block")

        p5_en = parse_utterance("Are POS transactions disabled?", state="AUTH_VERIFIED")
        p5_hi = parse_utterance("दुकान पर मेरा debit card decline हो रहा है। क्या POS transactions बंद हैं?", state="AUTH_VERIFIED")
        self.assertEqual(p5_en.tool_name, "get_debit_card_status")
        self.assertEqual(p5_hi.tool_name, "get_debit_card_status")

    def test_hindi_balance_correction_escalation_and_fd_premature(self) -> None:
        self.assertEqual(parse_utterance("मेरा बैलेंस बताइए", state="AUTH_VERIFIED").tool_name, "get_savings_balance")
        corr = parse_utterance("Tell me the balance in the account ending in 0001. Sorry, I meant 0002.", state="AUTH_VERIFIED")
        self.assertEqual(corr.tool_name, "get_savings_balance")
        self.assertEqual(corr.args["account_last4_hint"], "0002")

        esc = parse_utterance("Connect me to someone who can help.", state="AUTH_VERIFIED")
        self.assertEqual(esc.tool_name, "escalate_to_human")

        fd_brk = parse_utterance("If I break this FD today, approximately how much will I receive?", state="AUTH_VERIFIED")
        self.assertNotEqual(fd_brk.tool_name, "calculate_fd_maturity")
        self.assertEqual(fd_brk.direct_reply_key, "FD_PREMATURE_QUOTE")

    def test_loan_rate_ceiling_includes_up_to(self) -> None:
        reply, _, disc = format_tool_response(
            "get_official_rate",
            {
                "product_type": "PERSONAL_LOAN",
                "customer_segment": "GENERAL",
                "effective_date": "2026-04-23",
                "rates": [{"product_subtype": "Personal Loan", "rate_pct": "30.00", "notes": "Up to 30% p.a."}],
            },
            "en-IN",
        )
        self.assertIn("up to 30.00% p.a.", reply.lower())
        self.assertTrue(disc)

    def test_embedder_keyword_and_or_tsquery_strip_stopwords(self) -> None:
        kws = extract_keywords("I travel by air and want a card with airport lounge access")
        self.assertIn("lounge", kws)
        self.assertNotIn("the", kws)
        self.assertNotIn("want", kws)
        self.assertIn(" | ", build_or_tsquery("zero balance savings account"))


class TestNewJourneysAndBedrockToolAgent(unittest.IsolatedAsyncioTestCase):
    async def test_transactions_disambiguation_preserves_pending_tool(self) -> None:
        fsm = RedisFSM(_MemRedis())
        bank = _RichFakeBank()
        gw = PolicyGateway(fsm, IsolatedOTPService(fsm, "a" * 64), bank)
        dm = DialogueManager(fsm, gw)
        sid = (await fsm.create_session())["session_id"]
        await fsm.set_state(sid, SessionState.AUTH_VERIFIED, {"verified_cif_id": "CIF100001"})

        r1 = await dm.handle_turn(sid, "Show my last transactions")
        self.assertIn("0001", r1.reply_text)
        self.assertIn("0002", r1.reply_text)

        r2 = await dm.handle_turn(sid, "0001")
        self.assertEqual(r2.tool_used, "get_last_transactions")
        self.assertIn("NEFT Transfer", r2.reply_text)

    async def test_debit_unblock_and_credit_card_block_isolated(self) -> None:
        fsm = RedisFSM(_MemRedis())
        bank = _RichFakeBank(debit_status="TEMP_BLOCKED")
        gw = PolicyGateway(fsm, IsolatedOTPService(fsm, "a" * 64), bank)
        dm = DialogueManager(fsm, gw)
        sid = (await fsm.create_session())["session_id"]
        await fsm.set_state(sid, SessionState.AUTH_VERIFIED, {"verified_cif_id": "CIF100001"})

        r1 = await dm.handle_turn(sid, "I temporarily blocked my card yesterday. Can I enable it again?")
        self.assertEqual(r1.tool_used, "stage_debit_card_unblock")
        self.assertEqual(r1.state, "ACTION_STAGED")
        r2 = await dm.handle_turn(sid, "Yes, confirm")
        self.assertEqual(bank.debit["block_status"], "ACTIVE")
        self.assertIn("AUV-TXN-555111", r2.reply_text)

        r3 = await dm.handle_turn(sid, "My credit card is missing, block it immediately")
        self.assertEqual(r3.tool_used, "stage_credit_card_block")
        self.assertIn("0106", r3.reply_text)
        r4 = await dm.handle_turn(sid, "Yes, confirm")
        self.assertEqual(bank.credit["block_status"], "TEMP_BLOCKED")
        self.assertEqual(bank.debit["block_status"], "ACTIVE")
        self.assertIn("AUV-TXN-666222", r4.reply_text)

    async def test_bedrock_tool_agent_uses_gateway_and_cannot_bypass_auth(self) -> None:
        calls: list[dict[str, Any]] = []

        class _FakeBedrockClient:
            def __init__(self, responses: list[dict[str, Any]]) -> None:
                self._resps = list(responses)

            async def converse_with_tools(self, **kwargs: Any) -> dict[str, Any]:
                calls.append({**kwargs, "messages": list(kwargs["messages"])})
                return self._resps.pop(0)

        fake_llm = _FakeBedrockClient([
            {
                "stopReason": "tool_use",
                "usage": {"inputTokens": 120, "outputTokens": 30},
                "output": {"message": {"role": "assistant", "content": [
                    {"toolUse": {"toolUseId": "tu_1", "name": "get_savings_balance", "input": {"account_last4_hint": "0001"}}}
                ]}},
            },
            {
                "stopReason": "end_turn",
                "usage": {"inputTokens": 180, "outputTokens": 25},
                "output": {"message": {"role": "assistant", "content": [
                    {"text": "Please verify with your registered mobile number or CIF ID first."}
                ]}},
            },
        ])
        fsm = RedisFSM(_MemRedis())
        gw = PolicyGateway(fsm, IsolatedOTPService(fsm, "a" * 64), _RichFakeBank(), kb_handler=make_kb_handler(None))
        dm = DialogueManager(fsm, gw, llm=fake_llm, use_bedrock=True, allow_fallback=False)
        sid = (await fsm.create_session())["session_id"]

        resp = await dm.handle_turn(sid, "मेरा बैलेंस बताइए")
        self.assertEqual(resp.nlu_engine, "bedrock_converse")
        self.assertEqual(resp.warning, "AUTH_REQUIRED")
        self.assertEqual(resp.input_tokens, 300)
        self.assertEqual(resp.output_tokens, 55)
        self.assertNotIn("946213", resp.reply_text)
        tool_msg = calls[1]["messages"][-1]["content"][0]["toolResult"]
        self.assertEqual(tool_msg["status"], "error")


if __name__ == "__main__":
    unittest.main()
