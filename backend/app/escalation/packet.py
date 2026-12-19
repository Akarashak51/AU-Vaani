"""Structured 3-bullet warm-handoff packet builder (FR-30, API Contract §4)."""
from __future__ import annotations

import datetime as dt
from typing import Any

from app.security.redactor import mask_cif, mask_name_for_audit, redact_dict

VALID_DEPARTMENTS: tuple[str, ...] = (
    "CARDS_AND_FRAUD",
    "LOANS_AND_EMI",
    "CASA_OPS",
    "WEALTH_INSURANCE_MF",
)

_HIGH_PRIORITY_REASONS = frozenset({
    "UNAUTHORIZED_TRANSACTION_DISPUTE",
    "FRAUD",
    "CARD_STOLEN",
    "AUTH_LOCKOUT",
})

_NEXT_STEP_BY_DEPT = {
    "CARDS_AND_FRAUD": "Open card servicing / fraud dispute workflow; skip re-verification if AUTH_VERIFIED.",
    "LOANS_AND_EMI": "Review active loan/EMI schedule and assist with restructuring or repayment query.",
    "CASA_OPS": "Assist with savings account, KYC, or general operational servicing without repeating completed checks.",
    "WEALTH_INSURANCE_MF": "Connect caller with certified specialist for mutual funds, insurance, or 3-in-1 inquiries.",
}


def build_handoff_packet(
    *,
    interaction_id: str,
    department: str,
    reason: str,
    auth_status: str = "UNVERIFIED",
    cif_id: str | None = None,
    customer_name: str | None = None,
    preferred_language: str = "hinglish",
    sentiment: str = "NEUTRAL",
    actions_completed: list[dict[str, Any]] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    dept = (department or "CASA_OPS").strip().upper()
    if dept not in VALID_DEPARTMENTS:
        dept = "CASA_OPS"
    clean_reason = (reason or "CUSTOMER_REQUEST").strip().upper()[:64]
    priority = "HIGH" if clean_reason in _HIGH_PRIORITY_REASONS or sentiment.upper() == "FRUSTRATED" else "NORMAL"
    actions = redact_dict(list(actions_completed or []))
    cif_masked = (cif_id if (cif_id or "").startswith("CIF***") else mask_cif(cif_id)) if cif_id else None
    name_masked = mask_name_for_audit(customer_name) if customer_name else None

    bullet_1 = f"Escalation trigger: {clean_reason} routed to {dept} (language: {preferred_language}, sentiment: {sentiment.upper()})."
    if actions:
        refs = ", ".join(str(a.get("receipt_id") or a.get("action") or "completed") for a in actions[:3])
        bullet_2 = f"Completed prior actions in session: {refs}."
    else:
        bullet_2 = "No account or card mutations were executed prior to transfer."
    bullet_3 = (
        f"Caller authentication status: {auth_status}"
        + (f" ({cif_masked})." if cif_masked else ".")
        + (f" Note: {notes[:120]}" if notes else "")
    )

    return {
        "interaction_id": interaction_id,
        "department": dept,
        "priority": priority,
        "trigger_reason": clean_reason,
        "auth_status": auth_status,
        "cif_masked": cif_masked,
        "customer_masked_name": name_masked,
        "preferred_language": preferred_language,
        "sentiment": sentiment.upper(),
        "summary_bullets": [bullet_1, bullet_2, bullet_3],
        "actions_completed": actions,
        "recommended_next_step": _NEXT_STEP_BY_DEPT[dept],
        "integration_mode": "SIMULATED_MOCK_BANK",
        "escalated_at": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
    }
