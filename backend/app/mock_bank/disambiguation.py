"""Multi-account disambiguation helper (FR-09, LLD §9).

Never guesses when a verified caller holds 2 or 3 savings accounts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class AccountOption:
    account_id: str
    account_type: str
    account_last4: str
    balance_inr: str = "0.00"


@dataclass(frozen=True)
class Resolution:
    status: Literal["NO_ACCOUNT", "RESOLVED", "DISAMBIGUATION_REQUIRED"]
    account: AccountOption | None = None
    options: list[dict[str, str]] = field(default_factory=list)


def resolve_savings_account(
    accounts: list[AccountOption],
    hint_type: str | None = None,
    hint_last4: str | None = None,
) -> Resolution:
    if not accounts:
        return Resolution(status="NO_ACCOUNT")
    if len(accounts) == 1:
        return Resolution(status="RESOLVED", account=accounts[0])

    matches = accounts
    if hint_last4:
        clean_last4 = hint_last4.strip()[-4:]
        matches = [a for a in matches if a.account_last4 == clean_last4]
    if hint_type and len(matches) > 1:
        ht = hint_type.strip().lower()
        matches = [a for a in matches if a.account_type.lower() == ht]
    elif hint_type and not hint_last4:
        ht = hint_type.strip().lower()
        matches = [a for a in accounts if a.account_type.lower() == ht]

    if len(matches) == 1:
        return Resolution(status="RESOLVED", account=matches[0])

    pool = matches if matches else accounts
    options = [{"account_type": a.account_type, "last4": a.account_last4} for a in pool]
    return Resolution(status="DISAMBIGUATION_REQUIRED", options=options)
