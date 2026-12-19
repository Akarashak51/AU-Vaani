"""In-memory async fakes for offline unit & red-team testing (mirrors Redis Lua + PG ACID)."""
from __future__ import annotations

import datetime as dt
import re
import secrets
from typing import Any

import fakeredis.aioredis

from app.control_plane.errors import CardPermanentlyBlockedError, ForbiddenResourceError
from app.mock_bank.calculators import calculate_fd_maturity
from app.mock_bank.disambiguation import AccountOption, resolve_savings_account


class FakeAsyncRedis(fakeredis.aioredis.FakeRedis):
    """fakeredis (real Lua via lupa) so the SAME Lua scripts as production run in unit tests.

    `offline = True` simulates a Redis outage for fail-closed tests.
    """

    def __init__(self) -> None:
        super().__init__(decode_responses=False)
        self.offline = False

    async def execute_command(self, *args: Any, **options: Any) -> Any:
        if self.offline:
            raise ConnectionError("Simulated Redis outage")
        return await super().execute_command(*args, **options)


class FakeBankRepository:
    """In-memory simulated core bank with Customer A (multi-account) & Customer B (IDOR target)."""

    def __init__(self) -> None:
        self.customers = {
            "CIF100001": {"cif_id": "CIF100001", "first_name": "Rohan", "full_name": "Rohan Sharma", "mobile": "9876543210", "mobile_last4": "3210"},
            "CIF100002": {"cif_id": "CIF100002", "first_name": "Sunita", "full_name": "Sunita Verma", "mobile": "9123456789", "mobile_last4": "6789"},
        }
        self.accounts = {
            "CIF100001": [
                AccountOption("acc-a1", "Value", "1234", "45200.50"),
                AccountOption("acc-a2", "Royale", "5678", "215000.00"),
            ],
            "CIF100002": [
                AccountOption("acc-b1", "BSBDA", "9999", "8500.00"),
            ],
        }
        self.cards = {
            "card-a1": {"card_id": "card-a1", "cif_id": "CIF100001", "card_last4": "9104", "card_tier": "Visa Gold", "block_status": "ACTIVE", "ecom_enabled": True, "pos_enabled": True, "atm_enabled": True},
            "card-a-perm": {"card_id": "card-a-perm", "cif_id": "CIF100001", "card_last4": "0000", "card_tier": "Royale Debit Card", "block_status": "PERM_BLOCKED", "ecom_enabled": False, "pos_enabled": False, "atm_enabled": False},
            "card-b1": {"card_id": "card-b1", "cif_id": "CIF100002", "card_last4": "7777", "card_tier": "RuPay Classic", "block_status": "ACTIVE", "ecom_enabled": True, "pos_enabled": True, "atm_enabled": True},
        }
        self.receipts: dict[str, dict[str, Any]] = {}
        self.write_count = 0

    async def find_customer_by_identifier(self, identifier: str) -> dict[str, str] | None:
        raw = (identifier or "").strip().upper()
        digits = re.sub(r"\D", "", raw)
        for c in self.customers.values():
            if c["cif_id"] == raw or (len(digits) >= 10 and c["mobile"] == digits[-10:]):
                return c
        return None

    async def get_last_transactions(self, cif_id: str, account_type_hint: str | None = None, account_last4_hint: str | None = None, limit: int = 5) -> dict[str, Any]:
        res = resolve_savings_account(self.accounts.get(cif_id, []), account_type_hint, account_last4_hint)
        if res.status != "RESOLVED":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": res.status, "options": res.options}
        self.last_txn_limit = max(1, min(int(limit), 5))
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "transactions": []}

    async def list_savings_accounts(self, cif_id: str) -> dict[str, Any]:
        opts = self.accounts.get(cif_id, [])
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": len(opts), "accounts": [{"account_type": o.account_type, "account_last4": o.account_last4} for o in opts]}

    async def get_savings_balance(self, cif_id: str, account_type_hint: str | None = None, account_last4_hint: str | None = None) -> dict[str, Any]:
        res = resolve_savings_account(self.accounts.get(cif_id, []), account_type_hint, account_last4_hint)
        if res.status != "RESOLVED":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "status": res.status, "options": res.options}
        a = res.account
        assert a is not None
        return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "OK", "account_type": a.account_type, "account_last4": a.account_last4, "balance_inr": a.balance_inr, "currency": "INR"}

    async def get_fd_details(self, cif_id: str) -> dict[str, Any]:
        if cif_id == "CIF100001":
            return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 1, "fixed_deposits": [{"fd_ref_last4": "8412", "principal_inr": "250000.00", "interest_rate_pct": "7.50", "maturity_date": "2027-08-14"}]}
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": 0, "fixed_deposits": []}

    async def get_fd_maturity_projection(self, cif_id: str, fd_ref_last4: str | None = None, reference_date: dt.date | None = None) -> dict[str, Any]:
        ref = reference_date or dt.date(2026, 12, 12)
        return {"integration_mode": "SIMULATED_MOCK_BANK", "fd_ref_last4": "8412", **calculate_fd_maturity("250000.00", "7.50", dt.date(2027, 8, 14), reference_date=ref)}

    async def get_debit_card_status(self, cif_id: str, card_last4_hint: str | None = None) -> dict[str, Any]:
        mine = [dict(c) for c in self.cards.values() if c["cif_id"] == cif_id]
        if card_last4_hint:
            clean = card_last4_hint[-4:]
            mine = [c for c in mine if c["card_last4"] == clean]
            if not mine:
                raise ForbiddenResourceError("Debit card not found under the authenticated customer profile.")
        return {"integration_mode": "SIMULATED_MOCK_BANK", "count": len(mine), "debit_cards": mine}

    async def apply_debit_card_action(
        self,
        cif_id: str,
        card_id: str,
        action_type: str,
        idempotency_key: str,
        interaction_id: str,
        block_mode: str | None = None,
        reason: str | None = None,
        channel: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        if idempotency_key in self.receipts:
            return {**self.receipts[idempotency_key], "idempotent_replay": True}
        card = self.cards[card_id]
        if card["cif_id"] != cif_id:
            raise ForbiddenResourceError("Cross-customer write denied.")
        if card["block_status"] == "PERM_BLOCKED":
            raise CardPermanentlyBlockedError("Card is permanently blocked.")
        if action_type == "DEBIT_CARD_BLOCK":
            card["block_status"] = "PERM_BLOCKED" if block_mode == "PERMANENT" else "TEMP_BLOCKED"
        elif action_type == "DEBIT_CARD_CHANNEL_TOGGLE":
            card[f"{(channel or '').lower()}_enabled"] = bool(enabled)
        self.write_count += 1
        rec = {
            "integration_mode": "SIMULATED_MOCK_BANK",
            "receipt_id": f"AUV-TXN-{secrets.randbelow(900000) + 100000}",
            "card_last4": card["card_last4"],
            "card_tier": card["card_tier"],
            "action_type": action_type,
            "new_state": {"block_status": card["block_status"], "ecom_enabled": card["ecom_enabled"], "pos_enabled": card["pos_enabled"], "atm_enabled": card["atm_enabled"]},
            "verified": True,
        }
        self.receipts[idempotency_key] = rec
        return rec
