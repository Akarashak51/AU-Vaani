"""Amazon Bedrock Converse `toolConfig` declarations and banking system prompt."""
from __future__ import annotations

from typing import Any

_ACCOUNT_TYPES = ["BSBDA", "Vikaas", "Digital", "Value", "Platinum", "Royale"]
_PRODUCT_TYPES = [
    "SAVINGS", "FIXED_DEPOSIT", "NRO_FD", "NRE_FD", "FCNR_B", "RECURRING_DEPOSIT",
    "HOME_LOAN", "PERSONAL_LOAN", "VEHICLE_LOAN", "EDUCATION_LOAN", "BUSINESS_LOAN",
    "GOLD_LOAN", "LOCKER", "CREDIT_CARD", "CREDIT_CARD_CHARGE", "DEBIT_CARD_FEE",
    "REMITTANCE_FEE", "SERVICE_CHARGE",
]
_DEPARTMENTS = ["CARDS_AND_FRAUD", "LOANS_AND_EMI", "CASA_OPS", "WEALTH_INSURANCE_MF"]


def _spec(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return {"toolSpec": {"name": name, "description": description, "inputSchema": {"json": schema}}}


BEDROCK_TOOL_CONFIG: dict[str, Any] = {
    "tools": [
        _spec(
            "search_product_kb",
            "Search the approved AU Small Finance Bank knowledge base (.docx KBs) for product features, policies, eligibility, premature FD closure, auto-renewal, fees, and FAQs.",
            {
                "query": {"type": "string", "description": "Concise English banking search keywords."},
                "category": {"type": "string", "enum": ["CASA_TD", "ASSETS", "MF_INS_3IN1", "RATES"]},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            required=["query"],
        ),
        _spec(
            "get_official_rate",
            "Deterministic SQL lookup from official Rates at a Glance (effective 23 April 2026). Always use for interest rates, slabs, card annual fees, locker rents, or NEFT/IMPS/RTGS charges.",
            {
                "product_type": {"type": "string", "enum": _PRODUCT_TYPES},
                "customer_segment": {"type": "string", "enum": ["GENERAL", "SENIOR_CITIZEN"]},
                "tenure_days": {"type": "integer", "minimum": 1, "maximum": 3650},
                "amount_inr": {"type": "number", "minimum": 0},
            },
            required=["product_type"],
        ),
        _spec(
            "recommend_product",
            "Recommend suitable approved AU Bank products for a customer need.",
            {
                "need": {"type": "string", "description": "Short English description of the customer's need."},
                "category": {"type": "string", "enum": ["CASA_TD", "ASSETS", "MF_INS_3IN1"]},
            },
            required=["need"],
        ),
        _spec(
            "initiate_simulated_auth",
            "Start simulated OTP authentication when an unverified caller supplies their registered 10-digit mobile number or CIF ID.",
            {"identifier": {"type": "string", "description": "10-digit mobile number or CIF ID."}},
            required=["identifier"],
        ),
        _spec("list_savings_accounts", "List masked savings account types and last-4 digits for the authenticated caller.", {}),
        _spec("list_all_savings_balances", "Return balances of ALL savings accounts separately (plus total) when asked for both/all accounts.", {}),
        _spec(
            "get_savings_balance",
            "Fetch balance of a single savings account. Omit hints if unspecified to trigger disambiguation.",
            {
                "account_type_hint": {"type": "string", "enum": _ACCOUNT_TYPES},
                "account_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
            },
        ),
        _spec(
            "get_last_transactions",
            "Fetch up to 5 most recent transactions for a single savings account.",
            {
                "account_type_hint": {"type": "string", "enum": _ACCOUNT_TYPES},
                "account_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 5},
            },
        ),
        _spec(
            "search_transactions",
            "Search and filter transactions by type (CREDIT/DEBIT), keyword, min/max/approx amount, or days.",
            {
                "account_type_hint": {"type": "string", "enum": _ACCOUNT_TYPES},
                "account_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
                "all_accounts": {"type": "boolean"},
                "txn_type": {"type": "string", "enum": ["CREDIT", "DEBIT"]},
                "keyword": {"type": "string"},
                "min_amount": {"type": "number", "minimum": 0},
                "max_amount": {"type": "number", "minimum": 0},
                "approx_amount": {"type": "number", "minimum": 0},
                "days": {"type": "integer", "minimum": 1, "maximum": 365},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            },
        ),
        _spec("get_fd_details", "Fetch active Fixed Deposit principal balance, interest rate, and maturity date.", {}),
        _spec(
            "calculate_fd_maturity",
            "Compute deterministic projected FD maturity amount if held until maturity. NEVER use for breaking an FD today.",
            {"fd_ref_last4": {"type": "string", "pattern": "^[0-9]{4}$"}},
        ),
        _spec("get_loan_emi_details", "Fetch loan outstanding balance, EMI amount, EMIs paid, EMIs left, and next EMI due date.", {}),
        _spec("get_credit_card_summary", "Fetch credit card last-4, type, block status, outstanding, limit, available limit, bill date, and due date.", {}),
        _spec(
            "get_debit_card_status",
            "Fetch debit card last-4, tier, block status, and ECOM/POS/ATM status. Use for ALL status questions.",
            {"card_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"}},
        ),
        _spec("get_relationship_summary", "Fetch counts of products held by the caller.", {}),
        _spec("get_financial_summary", "Fetch total savings, total FDs, total deposits, total loan outstanding, highest balance/loan, and next due dates.", {}),
        _spec(
            "stage_debit_card_block",
            "Step 1 of 2: Stage a TEMPORARY or PERMANENT block on a DEBIT card ONLY when affirmatively requested. Never for 'don't block' or credit cards.",
            {
                "card_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
                "block_mode": {"type": "string", "enum": ["TEMPORARY", "PERMANENT"]},
                "reason": {"type": "string"},
            },
            required=["block_mode", "reason"],
        ),
        _spec(
            "stage_debit_card_unblock",
            "Step 1 of 2: Stage unblocking a TEMPORARILY blocked debit card.",
            {"card_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"}},
        ),
        _spec(
            "stage_debit_card_channel_toggle",
            "Step 1 of 2: Stage enabling/disabling ECOM, POS, or ATM on an ACTIVE debit card. Never for status questions or ATM-retained cards.",
            {
                "card_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
                "channel": {"type": "string", "enum": ["ECOM", "POS", "ATM"]},
                "enabled": {"type": "boolean"},
            },
            required=["channel", "enabled"],
        ),
        _spec(
            "stage_credit_card_block",
            "Step 1 of 2: Stage a TEMPORARY or PERMANENT block on a CREDIT card ONLY when explicitly requested.",
            {
                "card_last4_hint": {"type": "string", "pattern": "^[0-9]{4}$"},
                "block_mode": {"type": "string", "enum": ["TEMPORARY", "PERMANENT"]},
                "reason": {"type": "string"},
            },
            required=["block_mode", "reason"],
        ),
        _spec(
            "commit_staged_action",
            "Step 2 of 2: Execute a previously staged card action ONLY after read-back and unambiguous affirmative consent in a NEW turn.",
            {"confirm_token": {"type": "string"}},
            required=["confirm_token"],
        ),
        _spec("cancel_staged_action", "Cancel the currently staged card action without changing the database.", {}),
        _spec(
            "escalate_to_human",
            "Warm-transfer the caller to the appropriate human specialist department.",
            {
                "department": {"type": "string", "enum": _DEPARTMENTS},
                "reason": {"type": "string"},
            },
            required=["department", "reason"],
        ),
    ]
}


def build_system_prompt(*, state: str, language: str, slots: dict[str, Any], staged: dict[str, Any]) -> str:
    staged_view = {
        k: v for k, v in staged.items()
        if k in {"action_type", "card_last4", "card_tier", "channel", "enabled", "block_mode", "confirm_token"}
    }
    return (
        "You are AU Vaani, a helpful, concise multilingual inbound voice banking prototype for AU Small Finance Bank "
        "(AUreka Hackathon Track 3, operating strictly on SIMULATED_MOCK_BANK synthetic data).\n"
        f"Current server-side Redis FSM state: {state}\n"
        f"Caller preferred language: {language} (en-IN = English, hi-IN = polite Devanagari Hindi, hinglish = natural Romanized Hinglish).\n"
        f"Active session entity slots: {slots}\n"
        f"Currently staged pending card action (if any): {staged_view}\n\n"
        "STRICT RULES:\n"
        "1. Be concise and voice-friendly (2–3 natural sentences unless listing accounts/transactions). Use Indian rupee formatting (e.g., ₹9,46,213.00).\n"
        "2. NEVER invent interest rates, charges, balances, due dates, or transaction reference IDs. Only state facts returned by tools.\n"
        "3. When `get_official_rate` notes contain 'Up to'/'Upto' (e.g., loans: 'Up to 30% p.a.'), ALWAYS say 'up to X% p.a.' and note that actual terms depend on the customer's profile.\n"
        "4. NEVER stage a block/disable/change action for status questions or negated requests ('Don't block my card', 'Wait, don't block yet', 'Don't close the FD').\n"
        "5. Honor negated modifiers: 'permanently block mat karna, sirf temporary block kar do' means block_mode=TEMPORARY.\n"
        "6. Strictly separate DEBIT and CREDIT cards. If a card was retained/stuck in an ATM, call stage_debit_card_block (NOT channel toggle).\n"
        "7. On self-corrections ('0001, sorry, I meant 0002'), use the corrected value (0002).\n"
        "8. On premature FD break requests, do NOT call calculate_fd_maturity as if held to maturity. Explain honestly that the FD has not been closed and elapsed payout cannot be calculated without booking start date in simulated data; offer CASA_OPS transfer.\n"
        "9. If a field is absent from simulated bank data (minimum amount due, hold reasons, international/contactless sub-toggles, remaining lounge visits, EMI bounce/increase reasons, foreclosure quote, salary account label), say so honestly and offer transfer.\n"
        "10. For Hindi/Hinglish KB queries, pass concise English keywords in `query`/`need`.\n"
        "11. Never ask for or repeat spoken PINs, passwords, CVVs, or OTPs.\n"
        "12. Never claim a card action succeeded unless `commit_staged_action` returned `verified: true` with a `receipt_id`.\n"
    )
