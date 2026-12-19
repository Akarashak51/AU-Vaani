"""PostgreSQL-backed Simulated Core Banking repository (Task 4, FR-18 to FR-22).

Every query is strictly scoped by `cif_id` injected from the Redis Policy Gateway
(never supplied by the LLM). Sensitive card writes use `SELECT ... FOR UPDATE`
and persist idempotent receipts in `action_receipts`.
"""
from __future__ import annotations

import datetime as dt
import re
import secrets
import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.control_plane.errors import (
    CardPermanentlyBlockedError,
    ForbiddenResourceError,
    ResourceNotFoundError,
)
from app.db.models import (
    ActionReceipt,
    CreditCard,
    Customer,
    DebitCard,
    FixedDeposit,
    Loan,
    SavingsAccount,
    Transaction,
)
from app.mock_bank.calculators import (
    calculate_credit_card_metrics,
    calculate_fd_maturity,
    calculate_loan_metrics,
)
from app.mock_bank.disambiguation import AccountOption, resolve_savings_account

INTEGRATION_MODE = "SIMULATED_MOCK_BANK"


def _new_receipt_id() -> str:
    return f"AUV-TXN-{secrets.randbelow(900_000) + 100_000}"


class MockBankRepository:
    """Async SQLAlchemy repository over the simulated AUreka UC3 bank tables."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def find_customer_by_identifier(self, identifier: str) -> dict[str, str] | None:
        raw = (identifier or "").strip()
        if not raw:
            return None
        digits = re.sub(r"\D", "", raw)
        stmt = None
        if raw.upper().startswith("CIF"):
            stmt = select(Customer).where(func.upper(Customer.cif_id) == raw.upper())
        elif len(digits) >= 10:
            stmt = select(Customer).where(Customer.mobile_normalized == digits[-10:])
        else:
            stmt = select(Customer).where(func.upper(Customer.cif_id) == raw.upper())

        row = (await self.db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        first_name = row.full_name.split()[0] if row.full_name else "Customer"
        return {
            "cif_id": row.cif_id,
            "first_name": first_name,
            "full_name": row.full_name,
            "mobile_last4": row.mobile_last4,
        }

    async def _get_account_options(self, cif_id: str) -> list[AccountOption]:
        stmt = (
            select(SavingsAccount)
            .where(SavingsAccount.cif_id == cif_id)
            .order_by(SavingsAccount.account_slot_no)
        )
        rows = (await self.db.execute(stmt)).scalars().all()
        return [
            AccountOption(
                account_id=str(r.account_id),
                account_type=r.account_type,
                account_last4=r.account_last4,
                balance_inr=f"{r.balance_inr:.2f}",
            )
            for r in rows
        ]

    async def list_savings_accounts(self, cif_id: str) -> dict[str, Any]:
        opts = await self._get_account_options(cif_id)
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(opts),
            "accounts": [
                {"account_type": o.account_type, "account_last4": o.account_last4}
                for o in opts
            ],
        }

    async def get_savings_balance(
        self,
        cif_id: str,
        account_type_hint: str | None = None,
        account_last4_hint: str | None = None,
    ) -> dict[str, Any]:
        opts = await self._get_account_options(cif_id)
        res = resolve_savings_account(opts, account_type_hint, account_last4_hint)
        if res.status == "NO_ACCOUNT":
            return {"integration_mode": INTEGRATION_MODE, "status": "NO_ACCOUNT"}
        if res.status == "DISAMBIGUATION_REQUIRED":
            return {
                "integration_mode": INTEGRATION_MODE,
                "status": "DISAMBIGUATION_REQUIRED",
                "options": res.options,
            }
        acct = res.account
        assert acct is not None
        return {
            "integration_mode": INTEGRATION_MODE,
            "status": "OK",
            "account_type": acct.account_type,
            "account_last4": acct.account_last4,
            "balance_inr": acct.balance_inr,
            "currency": "INR",
        }

    async def get_last_transactions(
        self,
        cif_id: str,
        account_type_hint: str | None = None,
        account_last4_hint: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        opts = await self._get_account_options(cif_id)
        res = resolve_savings_account(opts, account_type_hint, account_last4_hint)
        if res.status != "RESOLVED":
            return {"integration_mode": INTEGRATION_MODE, "status": res.status, "options": res.options}
        acct = res.account
        assert acct is not None
        capped = max(1, min(int(limit), 5))
        stmt = (
            select(Transaction)
            .where(Transaction.account_id == uuid.UUID(acct.account_id))
            .order_by(desc(Transaction.txn_date), desc(Transaction.txn_id))
            .limit(capped)
        )
        rows = (await self.db.execute(stmt)).scalars().all()
        return {
            "integration_mode": INTEGRATION_MODE,
            "status": "OK",
            "account_type": acct.account_type,
            "account_last4": acct.account_last4,
            "transactions": [
                {
                    "date": r.txn_date.isoformat(),
                    "description": r.description,
                    "type": r.txn_type,
                    "amount_inr": f"{r.amount_inr:.2f}",
                }
                for r in rows
            ],
        }

    async def get_fd_details(self, cif_id: str) -> dict[str, Any]:
        stmt = select(FixedDeposit).where(FixedDeposit.cif_id == cif_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(rows),
            "fixed_deposits": [
                {
                    "fd_ref_last4": r.fd_ref_last4,
                    "principal_inr": f"{r.principal_inr:.2f}",
                    "interest_rate_pct": f"{r.interest_rate_pct:.2f}",
                    "maturity_date": r.maturity_date.isoformat(),
                }
                for r in rows
            ],
        }

    async def get_fd_maturity_projection(
        self, cif_id: str, fd_ref_last4: str | None = None, reference_date: dt.date | None = None
    ) -> dict[str, Any]:
        stmt = select(FixedDeposit).where(FixedDeposit.cif_id == cif_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        if not rows:
            return {"integration_mode": INTEGRATION_MODE, "status": "NO_FD"}
        target = rows[0]
        if fd_ref_last4:
            for r in rows:
                if r.fd_ref_last4 == fd_ref_last4.strip()[-4:]:
                    target = r
                    break
        calc = calculate_fd_maturity(
            principal_inr=target.principal_inr,
            annual_rate_pct=target.interest_rate_pct,
            maturity_date=target.maturity_date,
            start_date=target.start_date,
            reference_date=reference_date,
        )
        return {"integration_mode": INTEGRATION_MODE, "fd_ref_last4": target.fd_ref_last4, **calc}

    async def get_loan_emi_details(self, cif_id: str) -> dict[str, Any]:
        stmt = select(Loan).where(Loan.cif_id == cif_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(rows),
            "loans": [
                {
                    "loan_type": r.loan_type,
                    "emi_due_date": r.emi_due_date,
                    **calculate_loan_metrics(
                        r.outstanding_balance_inr, r.emi_amount_inr, r.emis_paid, r.emis_left
                    ),
                }
                for r in rows
            ],
        }

    async def get_credit_card_summary(self, cif_id: str) -> dict[str, Any]:
        stmt = select(CreditCard).where(CreditCard.cif_id == cif_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(rows),
            "credit_cards": [
                {
                    "card_last4": r.card_last4,
                    "card_type": r.card_type,
                    "bill_date": r.bill_date,
                    "credit_card_id": str(r.credit_card_id),
                    "due_date": r.due_date,
                    "block_status": getattr(r, "block_status", "ACTIVE"),
                    **calculate_credit_card_metrics(r.outstanding_inr, r.credit_limit_inr),
                }
                for r in rows
            ],
        }

    async def get_debit_card_status(self, cif_id: str, card_last4_hint: str | None = None) -> dict[str, Any]:
        stmt = select(DebitCard).where(DebitCard.cif_id == cif_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        if card_last4_hint:
            clean = card_last4_hint.strip()[-4:]
            matched = [r for r in rows if r.card_last4 == clean]
            if not matched:
                raise ForbiddenResourceError("Debit card not found under the authenticated customer profile.")
            rows = matched
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(rows),
            "debit_cards": [
                {
                    "card_id": str(r.card_id),
                    "card_last4": r.card_last4,
                    "card_tier": r.card_tier,
                    "block_status": r.block_status,
                    "ecom_enabled": r.ecom_enabled,
                    "pos_enabled": r.pos_enabled,
                    "atm_enabled": r.atm_enabled,
                }
                for r in rows
            ],
        }

    async def get_relationship_summary(self, cif_id: str) -> dict[str, Any]:
        sa_cnt = (await self.db.execute(select(func.count()).select_from(SavingsAccount).where(SavingsAccount.cif_id == cif_id))).scalar_one()
        fd_cnt = (await self.db.execute(select(func.count()).select_from(FixedDeposit).where(FixedDeposit.cif_id == cif_id))).scalar_one()
        ln_cnt = (await self.db.execute(select(func.count()).select_from(Loan).where(Loan.cif_id == cif_id))).scalar_one()
        dc_cnt = (await self.db.execute(select(func.count()).select_from(DebitCard).where(DebitCard.cif_id == cif_id))).scalar_one()
        cc_cnt = (await self.db.execute(select(func.count()).select_from(CreditCard).where(CreditCard.cif_id == cif_id))).scalar_one()
        return {
            "integration_mode": INTEGRATION_MODE,
            "products_held": {
                "savings_accounts": sa_cnt,
                "fixed_deposits": fd_cnt,
                "loans": ln_cnt,
                "debit_cards": dc_cnt,
                "credit_cards": cc_cnt,
            },
        }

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
        """ACID debit card mutation with row-level lock and idempotency receipt."""
        existing = (
            await self.db.execute(
                select(ActionReceipt).where(ActionReceipt.idempotency_key == idempotency_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return {
                "integration_mode": INTEGRATION_MODE,
                "receipt_id": existing.receipt_id,
                "idempotent_replay": True,
                "action_type": existing.action_type,
                "new_state": existing.new_state,
            }

        stmt = (
            select(DebitCard)
            .where(DebitCard.card_id == uuid.UUID(card_id))
            .with_for_update()
        )
        card = (await self.db.execute(stmt)).scalar_one_or_none()
        if card is None:
            raise ResourceNotFoundError("Debit card not found.")
        if card.cif_id != cif_id:
            raise ForbiddenResourceError("Cross-customer debit card modification denied.")
        if card.block_status == "PERM_BLOCKED":
            raise CardPermanentlyBlockedError(
                "This debit card is permanently blocked. Please connect with Cards & Fraud for card reissuance."
            )

        prev_state = {
            "block_status": card.block_status,
            "ecom_enabled": card.ecom_enabled,
            "pos_enabled": card.pos_enabled,
            "atm_enabled": card.atm_enabled,
        }

        if action_type == "DEBIT_CARD_BLOCK":
            card.block_status = "PERM_BLOCKED" if block_mode == "PERMANENT" else "TEMP_BLOCKED"
            card.block_reason = (reason or "")[:200]
            if card.block_status == "PERM_BLOCKED":
                card.ecom_enabled = False
                card.pos_enabled = False
                card.atm_enabled = False
        elif action_type == "DEBIT_CARD_UNBLOCK":
            if card.block_status == "ACTIVE":
                pass
            elif card.block_status == "TEMP_BLOCKED":
                card.block_status = "ACTIVE"
                card.block_reason = None
            else:
                raise CardPermanentlyBlockedError(
                    "This debit card is permanently blocked and cannot be unblocked. Please connect with Cards & Fraud for reissuance."
                )
        elif action_type == "DEBIT_CARD_CHANNEL_TOGGLE":
            if card.block_status != "ACTIVE":
                raise CardPermanentlyBlockedError(
                    "Channel toggles require an ACTIVE debit card."
                )
            ch = (channel or "").upper()
            flag = bool(enabled)
            if ch == "ECOM":
                card.ecom_enabled = flag
            elif ch == "POS":
                card.pos_enabled = flag
            elif ch == "ATM":
                card.atm_enabled = flag
            else:
                raise ValueError(f"Unsupported channel: {channel}")
        else:
            raise ValueError(f"Unsupported action_type: {action_type}")

        card.updated_at = dt.datetime.now(dt.UTC)
        new_state = {
            "block_status": card.block_status,
            "ecom_enabled": card.ecom_enabled,
            "pos_enabled": card.pos_enabled,
            "atm_enabled": card.atm_enabled,
        }
        receipt_id = _new_receipt_id()
        receipt = ActionReceipt(
            receipt_id=receipt_id,
            idempotency_key=idempotency_key,
            interaction_id=interaction_id,
            cif_id=cif_id,
            card_id=card.card_id,
            action_type=action_type,
            previous_state=prev_state,
            new_state=new_state,
        )
        self.db.add(receipt)
        await self.db.commit()
        return {
            "integration_mode": INTEGRATION_MODE,
            "receipt_id": receipt_id,
            "card_last4": card.card_last4,
            "card_tier": card.card_tier,
            "action_type": action_type,
            "new_state": new_state,
            "verified": True,
        }


    async def list_all_savings_balances(self, cif_id: str) -> dict[str, Any]:
        from decimal import Decimal

        opts = await self._get_account_options(cif_id)
        total = sum((Decimal(o.balance_inr) for o in opts), Decimal("0.00"))
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(opts),
            "total_savings_inr": f"{total:.2f}",
            "accounts": [
                {"account_type": o.account_type, "account_last4": o.account_last4, "balance_inr": o.balance_inr}
                for o in opts
            ],
        }

    async def search_transactions(
        self,
        cif_id: str,
        *,
        account_type_hint: str | None = None,
        account_last4_hint: str | None = None,
        all_accounts: bool = True,
        txn_type: str | None = None,
        keyword: str | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        approx_amount: float | None = None,
        days: int | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        from decimal import Decimal

        opts = await self._get_account_options(cif_id)
        if not opts:
            return {"integration_mode": INTEGRATION_MODE, "status": "NO_ACCOUNT", "transactions": []}

        acct_map = {o.account_id: o for o in opts}
        if account_type_hint or account_last4_hint or not all_accounts:
            res = resolve_savings_account(opts, account_type_hint, account_last4_hint)
            if res.status != "RESOLVED":
                return {"integration_mode": INTEGRATION_MODE, "status": res.status, "options": res.options}
            assert res.account is not None
            target_ids = [uuid.UUID(res.account.account_id)]
        else:
            target_ids = [uuid.UUID(o.account_id) for o in opts]

        stmt = select(Transaction).where(Transaction.account_id.in_(target_ids))
        if txn_type and txn_type.upper() in {"CREDIT", "DEBIT"}:
            stmt = stmt.where(Transaction.txn_type == txn_type.upper())
        if keyword:
            stmt = stmt.where(Transaction.description.ilike(f"%{keyword.strip()[:60]}%"))
        if approx_amount is not None:
            tol = max(Decimal("5.00"), Decimal(str(approx_amount)) * Decimal("0.02"))
            stmt = stmt.where(
                Transaction.amount_inr >= Decimal(str(approx_amount)) - tol,
                Transaction.amount_inr <= Decimal(str(approx_amount)) + tol,
            )
        else:
            if min_amount is not None:
                stmt = stmt.where(Transaction.amount_inr >= Decimal(str(min_amount)))
            if max_amount is not None:
                stmt = stmt.where(Transaction.amount_inr <= Decimal(str(max_amount)))
        if days is not None and int(days) > 0:
            cutoff = dt.date.today() - dt.timedelta(days=int(days))
            stmt = stmt.where(Transaction.txn_date >= cutoff)

        capped = max(1, min(int(limit), 10))
        rows = (
            await self.db.execute(stmt.order_by(desc(Transaction.txn_date), desc(Transaction.txn_id)).limit(capped))
        ).scalars().all()
        total_amt = sum((r.amount_inr for r in rows), Decimal("0.00"))
        return {
            "integration_mode": INTEGRATION_MODE,
            "status": "OK",
            "count": len(rows),
            "total_amount_inr": f"{total_amt:.2f}",
            "transactions": [
                {
                    "account_last4": acct_map[str(r.account_id)].account_last4,
                    "date": r.txn_date.isoformat(),
                    "description": r.description,
                    "type": r.txn_type,
                    "amount_inr": f"{r.amount_inr:.2f}",
                }
                for r in rows
            ],
        }

    async def get_financial_summary(self, cif_id: str) -> dict[str, Any]:
        from decimal import Decimal

        accts = await self._get_account_options(cif_id)
        fds = (await self.db.execute(select(FixedDeposit).where(FixedDeposit.cif_id == cif_id).order_by(FixedDeposit.maturity_date.asc()))).scalars().all()
        loans = (await self.db.execute(select(Loan).where(Loan.cif_id == cif_id))).scalars().all()
        dcs = (await self.db.execute(select(DebitCard).where(DebitCard.cif_id == cif_id))).scalars().all()
        ccs = (await self.db.execute(select(CreditCard).where(CreditCard.cif_id == cif_id))).scalars().all()

        tot_sa = sum((Decimal(a.balance_inr) for a in accts), Decimal("0.00"))
        tot_fd = sum((f.principal_inr for f in fds), Decimal("0.00"))
        tot_loans = sum((ln.outstanding_balance_inr for ln in loans), Decimal("0.00"))
        top_sa = max(accts, key=lambda a: Decimal(a.balance_inr)) if accts else None
        top_loan = max(loans, key=lambda ln: ln.outstanding_balance_inr) if loans else None

        return {
            "integration_mode": INTEGRATION_MODE,
            "products_held": {
                "savings_accounts": len(accts),
                "fixed_deposits": len(fds),
                "loans": len(loans),
                "debit_cards": len(dcs),
                "credit_cards": len(ccs),
            },
            "total_savings_inr": f"{tot_sa:.2f}",
            "total_fd_inr": f"{tot_fd:.2f}",
            "total_deposits_inr": f"{(tot_sa + tot_fd):.2f}",
            "total_loans_outstanding_inr": f"{tot_loans:.2f}",
            "highest_savings_account": (
                {"account_type": top_sa.account_type, "account_last4": top_sa.account_last4, "balance_inr": top_sa.balance_inr}
                if top_sa else None
            ),
            "highest_loan": (
                {"loan_type": top_loan.loan_type, "outstanding_balance_inr": f"{top_loan.outstanding_balance_inr:.2f}"}
                if top_loan else None
            ),
            "next_fd_maturity_date": fds[0].maturity_date.isoformat() if fds else None,
            "next_emi_due_date": loans[0].emi_due_date if loans else None,
            "next_cc_due_date": ccs[0].due_date if ccs else None,
        }

    async def apply_credit_card_block(
        self,
        *,
        cif_id: str,
        credit_card_id: str,
        block_mode: str,
        reason: str,
        idempotency_key: str,
        interaction_id: str,
    ) -> dict[str, Any]:
        existing = (
            await self.db.execute(select(ActionReceipt).where(ActionReceipt.idempotency_key == idempotency_key))
        ).scalar_one_or_none()
        if existing is not None:
            return {
                "integration_mode": INTEGRATION_MODE,
                "receipt_id": existing.receipt_id,
                "idempotent_replay": True,
                "action_type": existing.action_type,
                "new_state": existing.new_state,
            }

        stmt = select(CreditCard).where(CreditCard.credit_card_id == uuid.UUID(credit_card_id)).with_for_update()
        cc = (await self.db.execute(stmt)).scalar_one_or_none()
        if cc is None:
            raise ResourceNotFoundError("Credit card not found.")
        if cc.cif_id != cif_id:
            raise ForbiddenResourceError("Cross-customer credit card modification denied.")
        if cc.block_status == "PERM_BLOCKED":
            raise CardPermanentlyBlockedError(
                "This credit card is already permanently blocked. Please connect with Cards & Fraud for reissuance."
            )

        prev_state = {"block_status": cc.block_status}
        cc.block_status = "PERM_BLOCKED" if block_mode == "PERMANENT" else "TEMP_BLOCKED"
        cc.block_reason = (reason or "")[:200]
        cc.updated_at = dt.datetime.now(dt.UTC)
        new_state = {"block_status": cc.block_status}

        receipt_id = _new_receipt_id()
        receipt = ActionReceipt(
            receipt_id=receipt_id,
            idempotency_key=idempotency_key,
            interaction_id=interaction_id,
            cif_id=cif_id,
            card_id=None,
            credit_card_id=cc.credit_card_id,
            action_type="CREDIT_CARD_BLOCK",
            previous_state=prev_state,
            new_state=new_state,
        )
        self.db.add(receipt)
        await self.db.commit()
        return {
            "integration_mode": INTEGRATION_MODE,
            "receipt_id": receipt_id,
            "card_kind": "CREDIT_CARD",
            "card_last4": cc.card_last4,
            "card_tier": cc.card_type,
            "action_type": "CREDIT_CARD_BLOCK",
            "new_state": new_state,
            "verified": True,
        }
