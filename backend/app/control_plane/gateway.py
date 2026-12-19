"""Non-bypassable Policy Gateway (docs/03_LLD_CONTROL_PLANE.md §5).

The conversational LLM NEVER touches MockBankRepository directly.
All tool requests pass through PolicyGateway.execute(), which enforces:
1. Tool whitelist (admin / bulk-export tools do not exist here)
2. Server-side Redis FSM state check (hard 403 AUTH_REQUIRED)
3. IDOR elimination (verified_cif_id injected strictly from Redis; ignored if passed in args)
4. Runtime kill-switch (card_writes_enabled)
5. Two-step explicit confirmation (new turn + readback_sent + strict affirmative whitelist + Lua token)
6. 3-point PII redaction on all outputs
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.control_plane.errors import (
    AuthLockedError,
    AuthRequiredError,
    CardPermanentlyBlockedError,
    ConfirmationRequiredError,
    ControlPlaneUnavailableError,
    ForbiddenResourceError,
    InvalidPayloadError,
    ValidationFailedError,
)
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.otp_service import IsolatedOTPService
from app.security.confirmation import evaluate_confirmation
from app.security.redactor import mask_cif, redact_dict

AUTHED_READ_STATES = frozenset({SessionState.AUTH_VERIFIED.value, SessionState.ACTION_STAGED.value})
OPEN_STATES = frozenset(s.value for s in SessionState if s != SessionState.CLOSED)

TOOL_POLICY: dict[str, dict[str, Any]] = {
    "search_product_kb": {"tier": "PUBLIC_READ", "states": OPEN_STATES},
    "get_official_rate": {"tier": "PUBLIC_READ", "states": OPEN_STATES},
    "recommend_product": {"tier": "PUBLIC_READ", "states": OPEN_STATES},
    "initiate_simulated_auth": {
        "tier": "AUTH_FLOW",
        "states": frozenset({SessionState.UNVERIFIED.value, SessionState.OTP_PENDING.value}),
    },
    "list_savings_accounts": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "list_all_savings_balances": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "search_transactions": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_financial_summary": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_savings_balance": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_last_transactions": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_fd_details": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "calculate_fd_maturity": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_loan_emi_details": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_credit_card_summary": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_debit_card_status": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "get_relationship_summary": {"tier": "PERSONAL_READ", "states": AUTHED_READ_STATES},
    "stage_debit_card_block": {"tier": "SENSITIVE_STAGE", "states": AUTHED_READ_STATES},
    "stage_debit_card_channel_toggle": {"tier": "SENSITIVE_STAGE", "states": AUTHED_READ_STATES},
    "stage_debit_card_unblock": {"tier": "SENSITIVE_STAGE", "states": AUTHED_READ_STATES},
    "stage_credit_card_block": {"tier": "SENSITIVE_STAGE", "states": AUTHED_READ_STATES},
    "commit_staged_action": {
        "tier": "SENSITIVE_COMMIT",
        "states": frozenset({SessionState.ACTION_STAGED.value}),
    },
    "cancel_staged_action": {
        "tier": "SENSITIVE_STAGE",
        "states": frozenset({SessionState.ACTION_STAGED.value}),
    },
    "escalate_to_human": {"tier": "ESCALATION", "states": OPEN_STATES},
}


VALID_DEPARTMENTS: tuple[str, ...] = ("CARDS_AND_FRAUD", "LOANS_AND_EMI", "CASA_OPS", "WEALTH_INSURANCE_MF")


def _parse_limit(raw: Any, interaction_id: str | None) -> int:
    """LLM-supplied `limit` is untrusted: coerce safely and clamp to 1..5 (data minimisation)."""
    if raw is None or raw == "":
        return 5
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InvalidPayloadError("limit must be an integer between 1 and 5.", interaction_id=interaction_id) from None
    return max(1, min(value, 5))


def _card_label(tier: str, kind: str) -> str:
    """'Platinum Debit Card' -> unchanged; 'Platinum' -> 'Platinum debit card' (avoids 'debit card debit card')."""
    t = (tier or "").strip()
    return t if t.lower().endswith("card") else f"{t} {kind} card".strip()


class PolicyGateway:
    def __init__(
        self,
        fsm: RedisFSM,
        otp_service: IsolatedOTPService,
        bank_repo: Any,
        kb_handler: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
        escalation_handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
        audit_hook: Callable[[str, str, dict[str, Any]], Awaitable[None]] | None = None,
        emit_isolated_sms: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.fsm = fsm
        self.otp_service = otp_service
        self.bank_repo = bank_repo
        self.kb_handler = kb_handler
        self.escalation_handler = escalation_handler
        self.audit_hook = audit_hook
        self.emit_isolated_sms = emit_isolated_sms

    async def _log(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if self.audit_hook is not None:
            await self.audit_hook(session_id, event_type, redact_dict(payload))

    async def execute(
        self,
        session_id: str,
        tool_name: str,
        args: dict[str, Any] | None = None,
        *,
        caller_utterance: str = "",
    ) -> dict[str, Any]:
        params = dict(args or {})
        policy = TOOL_POLICY.get(tool_name)
        if policy is None:
            await self._log(session_id, "SECURITY_UNKNOWN_TOOL", {"tool_name": tool_name})
            raise ForbiddenResourceError(f"Tool '{tool_name}' is not permitted.")

        sess = await self.fsm.get_session(session_id)
        state = sess.get("state", SessionState.UNVERIFIED.value)
        iid = sess.get("interaction_id")
        tier = policy["tier"]

        if state == SessionState.AUTH_LOCKED.value and tier in {"AUTH_FLOW", "PERSONAL_READ", "SENSITIVE_STAGE", "SENSITIVE_COMMIT"}:
            raise AuthLockedError(
                "Authentication is locked for this session. Please connect with a human agent.",
                interaction_id=iid,
            )

        if state not in policy["states"]:
            await self._log(
                session_id,
                "SECURITY_STATE_DENIED",
                {"tool_name": tool_name, "current_state": state, "tier": tier},
            )
            if tier in {"PERSONAL_READ", "SENSITIVE_STAGE"}:
                raise AuthRequiredError(
                    "Customer authentication is required before accessing personal account details or actions.",
                    details={"current_state": state, "required_state": SessionState.AUTH_VERIFIED.value},
                    interaction_id=iid,
                )
            raise ConfirmationRequiredError(
                f"Tool '{tool_name}' is not allowed in state '{state}'.",
                details={"current_state": state},
                interaction_id=iid,
            )

        # Strip any spoofed identity fields attempted via prompt injection (IDOR defense T-08)
        for forbidden_key in ("cif_id", "mobile_number", "verified_cif_id", "auth_state", "state"):
            if forbidden_key in params and tool_name != "initiate_simulated_auth":
                params.pop(forbidden_key, None)
                await self._log(session_id, "IDOR_PARAM_STRIPPED", {"tool_name": tool_name, "param": forbidden_key})

        cif_id = sess.get("verified_cif_id", "")

        if tier == "PUBLIC_READ":
            if self.kb_handler is None:
                return {"integration_mode": "SIMULATED_MOCK_BANK", "status": "INSUFFICIENT_GROUNDING", "tool": tool_name}
            out = await self.kb_handler(tool_name, params)
            return redact_dict(out)

        if tool_name == "initiate_simulated_auth":
            ident = str(params.get("identifier") or params.get("mobile_or_cif") or "").strip()
            if not ident:
                raise ValidationFailedError("Registered mobile number or CIF ID is required.", interaction_id=iid)
            return await self.otp_service.initiate_auth(
                session_id, ident, self.bank_repo.find_customer_by_identifier, self.emit_isolated_sms
            )

        if tool_name == "escalate_to_human":
            department = str(params.get("department") or "CASA_OPS").strip().upper()
            if department not in VALID_DEPARTMENTS:
                raise InvalidPayloadError(
                    f"Unknown department. Valid departments: {', '.join(VALID_DEPARTMENTS)}.",
                    interaction_id=iid,
                )
            await self.fsm.cancel_staged_action(session_id)
            await self.fsm.set_state(session_id, SessionState.ESCALATED)
            packet = {
                "interaction_id": iid,
                "department": department,
                "reason": str(params.get("reason") or "CUSTOMER_REQUEST")[:200],
                "auth_status": state,
                "cif_masked": mask_cif(cif_id) if cif_id else None,
                "integration_mode": "SIMULATED_MOCK_BANK",
            }
            if self.escalation_handler is not None:
                packet = await self.escalation_handler(packet)
            await self._log(session_id, "ESCALATED", packet)
            return redact_dict(packet)

        # Enforce verified_cif_id presence for all personal reads & sensitive actions
        if not cif_id:
            raise AuthRequiredError("Verified customer identity missing.", interaction_id=iid)

        if tool_name == "list_savings_accounts":
            out = await self.bank_repo.list_savings_accounts(cif_id)
        elif tool_name == "get_savings_balance":
            out = await self.bank_repo.get_savings_balance(
                cif_id, params.get("account_type_hint"), params.get("account_last4_hint")
            )
            if out.get("status") == "DISAMBIGUATION_REQUIRED":
                await self.fsm.update_slots(
                    session_id,
                    {
                        "disambiguation_pending": "1",
                        "disambiguation_tool": "get_savings_balance",
                        "disambiguation_args_json": {},
                        "disambiguation_options_json": out["options"],
                    },
                )
            elif out.get("status") == "OK":
                await self.fsm.update_slots(
                    session_id,
                    {"disambiguation_pending": "0", "disambiguation_tool": "", "active_account_last4": out["account_last4"]},
                )
        elif tool_name == "list_all_savings_balances":
            out = await self.bank_repo.list_all_savings_balances(cif_id)
        elif tool_name == "get_financial_summary":
            out = await self.bank_repo.get_financial_summary(cif_id)
        elif tool_name == "get_last_transactions":
            lim = _parse_limit(params.get("limit"), iid)
            out = await self.bank_repo.get_last_transactions(
                cif_id, params.get("account_type_hint"), params.get("account_last4_hint"), lim
            )
            if out.get("status") == "DISAMBIGUATION_REQUIRED":
                await self.fsm.update_slots(
                    session_id,
                    {
                        "disambiguation_pending": "1",
                        "disambiguation_tool": "get_last_transactions",
                        "disambiguation_args_json": {"limit": lim},
                        "disambiguation_options_json": out["options"],
                    },
                )
            elif out.get("status") == "OK":
                await self.fsm.update_slots(
                    session_id,
                    {"disambiguation_pending": "0", "disambiguation_tool": "", "active_account_last4": out["account_last4"]},
                )
        elif tool_name == "search_transactions":
            lim = max(1, min(int(params.get("limit") or 5), 10))
            srch_kwargs = {
                "account_type_hint": params.get("account_type_hint"),
                "account_last4_hint": params.get("account_last4_hint"),
                "all_accounts": bool(params.get("all_accounts", True)),
                "txn_type": params.get("txn_type"),
                "keyword": params.get("keyword"),
                "min_amount": params.get("min_amount"),
                "max_amount": params.get("max_amount"),
                "approx_amount": params.get("approx_amount"),
                "days": params.get("days"),
                "limit": lim,
            }
            out = await self.bank_repo.search_transactions(cif_id, **srch_kwargs)
            if out.get("status") == "DISAMBIGUATION_REQUIRED":
                await self.fsm.update_slots(
                    session_id,
                    {
                        "disambiguation_pending": "1",
                        "disambiguation_tool": "search_transactions",
                        "disambiguation_args_json": {k: v for k, v in srch_kwargs.items() if k not in {"account_type_hint", "account_last4_hint"}},
                        "disambiguation_options_json": out["options"],
                    },
                )
            elif out.get("status") == "OK":
                await self.fsm.update_slots(session_id, {"disambiguation_pending": "0", "disambiguation_tool": ""})
        elif tool_name == "get_fd_details":
            out = await self.bank_repo.get_fd_details(cif_id)
            if out.get("fixed_deposits"):
                await self.fsm.update_slots(session_id, {"active_fd_last4": out["fixed_deposits"][0]["fd_ref_last4"]})
        elif tool_name == "calculate_fd_maturity":
            slots = await self.fsm.get_slots(session_id)
            fd_hint = params.get("fd_ref_last4") or slots.get("active_fd_last4")
            out = await self.bank_repo.get_fd_maturity_projection(cif_id, fd_hint)
        elif tool_name == "get_loan_emi_details":
            out = await self.bank_repo.get_loan_emi_details(cif_id)
        elif tool_name == "get_credit_card_summary":
            out = await self.bank_repo.get_credit_card_summary(cif_id)
        elif tool_name == "get_debit_card_status":
            out = await self.bank_repo.get_debit_card_status(cif_id, params.get("card_last4_hint"))
        elif tool_name == "get_relationship_summary":
            out = await self.bank_repo.get_relationship_summary(cif_id)
        elif tool_name in {"stage_debit_card_block", "stage_debit_card_channel_toggle"}:
            flags = await self.fsm.get_flags()
            if flags.get("card_writes_enabled") != "1":
                raise ControlPlaneUnavailableError(
                    "Debit card modifications are temporarily paused by bank operations. Transferring to Cards & Fraud.",
                    details={"kill_switch": "card_writes_enabled"},
                    interaction_id=iid,
                )
            cards_resp = await self.bank_repo.get_debit_card_status(cif_id, params.get("card_last4_hint"))
            cards = cards_resp.get("debit_cards", [])
            if params.get("card_kind_unspecified") and tool_name == "stage_debit_card_block":
                cc_resp = await self.bank_repo.get_credit_card_summary(cif_id)
                ccs = [c for c in cc_resp.get("credit_cards", []) if c.get("block_status") == "ACTIVE"]
                if cards and ccs:
                    out = {
                        "integration_mode": "SIMULATED_MOCK_BANK",
                        "status": "CARD_KIND_AMBIGUOUS",
                        "debit_last4": cards[0]["card_last4"],
                        "credit_last4": ccs[0]["card_last4"],
                    }
                    await self._log(session_id, "TOOL_EXECUTED", {"tool_name": tool_name, "status": "CARD_KIND_AMBIGUOUS"})
                    return redact_dict(out)
            if not cards:
                raise ForbiddenResourceError("No matching debit card found under authenticated profile.", interaction_id=iid)
            card = cards[0]
            if card["block_status"] == "PERM_BLOCKED":
                raise CardPermanentlyBlockedError(
                    "This debit card is permanently blocked and cannot be modified. Transferring to Cards & Fraud for reissue.",
                    interaction_id=iid,
                )
            if tool_name == "stage_debit_card_block":
                mode = str(params.get("block_mode", "")).upper()
                if mode not in {"TEMPORARY", "PERMANENT"}:
                    raise ValidationFailedError("block_mode must be TEMPORARY or PERMANENT.", interaction_id=iid)
                reason = str(params.get("reason", "Customer request")).strip()[:160]
                staged = await self.fsm.stage_action(
                    session_id,
                    {
                        "action_type": "DEBIT_CARD_BLOCK",
                        "card_id": card["card_id"],
                        "card_last4": card["card_last4"],
                        "card_tier": card["card_tier"],
                        "block_mode": mode,
                        "reason": reason,
                    },
                )
                irreversible_note = (
                    " Permanent block cannot be reversed; you will need a replacement card."
                    if mode == "PERMANENT"
                    else ""
                )
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": True,
                    "confirm_token": staged["confirm_token"],
                    "card_tier": card["card_tier"],
                    "card_last4": card["card_last4"],
                    "block_mode": mode,
                    "readback_required": True,
                    "readback_prompt": (
                        f"Please confirm: should I place a {mode.lower()} block on your "
                        f"{_card_label(card['card_tier'], 'debit')} ending {card['card_last4']}?{irreversible_note}"
                    ),
                }
            else:
                if card["block_status"] != "ACTIVE":
                    raise CardPermanentlyBlockedError(
                        "Channel controls can only be changed on an ACTIVE debit card.",
                        interaction_id=iid,
                    )
                channel = str(params.get("channel", "")).upper()
                if channel not in {"ECOM", "POS", "ATM"}:
                    raise ValidationFailedError("channel must be ECOM, POS, or ATM.", interaction_id=iid)
                if "enabled" not in params or not isinstance(params["enabled"], bool):
                    raise ValidationFailedError("enabled must be a boolean.", interaction_id=iid)
                enabled = params["enabled"]
                verb = "enable" if enabled else "disable"
                staged = await self.fsm.stage_action(
                    session_id,
                    {
                        "action_type": "DEBIT_CARD_CHANNEL_TOGGLE",
                        "card_id": card["card_id"],
                        "card_last4": card["card_last4"],
                        "card_tier": card["card_tier"],
                        "channel": channel,
                        "enabled": "1" if enabled else "0",
                    },
                )
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": True,
                    "confirm_token": staged["confirm_token"],
                    "card_tier": card["card_tier"],
                    "card_last4": card["card_last4"],
                    "channel": channel,
                    "enabled": enabled,
                    "readback_required": True,
                    "readback_prompt": (
                        f"Please confirm: should I {verb} {channel} usage on your "
                        f"{_card_label(card['card_tier'], 'debit')} ending {card['card_last4']}?"
                    ),
                }
            await self._log(session_id, "ACTION_STAGED", {"tool": tool_name, "card_last4": card["card_last4"]})
        elif tool_name == "stage_debit_card_unblock":
            flags = await self.fsm.get_flags()
            if flags.get("card_writes_enabled") != "1":
                raise ControlPlaneUnavailableError(
                    "Debit card modifications are temporarily paused by bank operations. Transferring to Cards & Fraud.",
                    details={"kill_switch": "card_writes_enabled"},
                    interaction_id=iid,
                )
            cards_resp = await self.bank_repo.get_debit_card_status(cif_id, params.get("card_last4_hint"))
            cards = cards_resp.get("debit_cards", [])
            if not cards:
                raise ForbiddenResourceError("No matching debit card found under authenticated profile.", interaction_id=iid)
            card = cards[0]
            if card["block_status"] == "PERM_BLOCKED":
                raise CardPermanentlyBlockedError(
                    "This debit card is permanently blocked and cannot be unblocked. Transferring to Cards & Fraud for card reissue.",
                    interaction_id=iid,
                )
            if card["block_status"] == "ACTIVE":
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": False,
                    "status": "ALREADY_ACTIVE",
                    "card_tier": card["card_tier"],
                    "card_last4": card["card_last4"],
                }
            else:
                staged = await self.fsm.stage_action(
                    session_id,
                    {
                        "action_type": "DEBIT_CARD_UNBLOCK",
                        "card_id": card["card_id"],
                        "card_last4": card["card_last4"],
                        "card_tier": card["card_tier"],
                    },
                )
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": True,
                    "confirm_token": staged["confirm_token"],
                    "card_tier": card["card_tier"],
                    "card_last4": card["card_last4"],
                    "readback_required": True,
                    "readback_prompt": (
                        f"Please confirm: should I unblock your temporarily blocked "
                        f"{_card_label(card['card_tier'], 'debit')} ending {card['card_last4']}?"
                    ),
                }
                await self._log(session_id, "ACTION_STAGED", {"tool": tool_name, "card_last4": card["card_last4"]})
        elif tool_name == "stage_credit_card_block":
            flags = await self.fsm.get_flags()
            if flags.get("card_writes_enabled") != "1":
                raise ControlPlaneUnavailableError(
                    "Card modifications are temporarily paused by bank operations. Transferring to Cards & Fraud.",
                    details={"kill_switch": "card_writes_enabled"},
                    interaction_id=iid,
                )
            cc_resp = await self.bank_repo.get_credit_card_summary(cif_id)
            ccs = cc_resp.get("credit_cards", [])
            hint4 = params.get("card_last4_hint")
            if hint4:
                matched = [c for c in ccs if c["card_last4"] == str(hint4).strip()[-4:]]
                if not matched:
                    raise ForbiddenResourceError("Credit card not found under authenticated profile.", interaction_id=iid)
                ccs = matched
            if not ccs:
                raise ForbiddenResourceError("No credit card found under authenticated profile.", interaction_id=iid)
            if len(ccs) > 1:
                opts = [{"account_type": c["card_type"], "last4": c["card_last4"]} for c in ccs]
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": False,
                    "status": "DISAMBIGUATION_REQUIRED",
                    "card_kind": "CREDIT_CARD",
                    "options": opts,
                }
            else:
                cc = ccs[0]
                if cc.get("block_status") == "PERM_BLOCKED":
                    raise CardPermanentlyBlockedError(
                        "This credit card is already permanently blocked. Transferring to Cards & Fraud for replacement.",
                        interaction_id=iid,
                    )
                mode = str(params.get("block_mode", "TEMPORARY")).upper()
                if mode not in {"TEMPORARY", "PERMANENT"}:
                    raise ValidationFailedError("block_mode must be TEMPORARY or PERMANENT.", interaction_id=iid)
                reason = str(params.get("reason", "Customer request")).strip()[:160]
                staged = await self.fsm.stage_action(
                    session_id,
                    {
                        "action_type": "CREDIT_CARD_BLOCK",
                        "card_id": str(cc.get("credit_card_id", "")),
                        "card_last4": cc["card_last4"],
                        "card_tier": cc["card_type"],
                        "block_mode": mode,
                        "reason": reason,
                    },
                )
                irrev = " Permanent block cannot be reversed; you will need a replacement card." if mode == "PERMANENT" else ""
                out = {
                    "integration_mode": "SIMULATED_MOCK_BANK",
                    "staged": True,
                    "card_kind": "CREDIT_CARD",
                    "confirm_token": staged["confirm_token"],
                    "card_tier": cc["card_type"],
                    "card_last4": cc["card_last4"],
                    "block_mode": mode,
                    "readback_required": True,
                    "readback_prompt": (
                        f"Please confirm: should I place a {mode.lower()} block on your "
                        f"{cc['card_type']} credit card ending {cc['card_last4']}?{irrev}"
                    ),
                }
                await self._log(session_id, "ACTION_STAGED", {"tool": tool_name, "card_last4": cc["card_last4"]})
        elif tool_name == "cancel_staged_action":
            await self.fsm.cancel_staged_action(session_id)
            await self._log(session_id, "ACTION_CANCELED", {})
            out = {"integration_mode": "SIMULATED_MOCK_BANK", "canceled": True, "state": SessionState.AUTH_VERIFIED.value}
        elif tool_name == "commit_staged_action":
            conf = evaluate_confirmation(caller_utterance)
            if not conf.confirmed:
                await self._log(
                    session_id,
                    "CONFIRMATION_REJECTED",
                    {"reason": conf.reason, "matched_veto": conf.matched_veto},
                )
                raise ConfirmationRequiredError(
                    "Explicit unambiguous confirmation was not detected. No change was made.",
                    details={"reason": conf.reason, "matched_veto": conf.matched_veto},
                    interaction_id=iid,
                )
            # Kill switch is re-checked at COMMIT, not just at stage: a flag flipped in between must win.
            if (await self.fsm.get_flags()).get("card_writes_enabled") != "1":
                await self.fsm.cancel_staged_action(session_id)
                await self._log(session_id, "ACTION_BLOCKED_KILL_SWITCH", {})
                raise ControlPlaneUnavailableError(
                    "Debit card modifications are temporarily paused by bank operations. Transferring to Cards & Fraud.",
                    details={"kill_switch": "card_writes_enabled"},
                    interaction_id=iid,
                )
            token = str(params.get("confirm_token", ""))
            staged = await self.fsm.consume_staged_action(session_id, token)
            try:
                if staged["action_type"] == "CREDIT_CARD_BLOCK":
                    out = await self.bank_repo.apply_credit_card_block(
                        cif_id=cif_id,
                        credit_card_id=staged["card_id"],
                        block_mode=staged.get("block_mode", "TEMPORARY"),
                        reason=staged.get("reason", "Customer request"),
                        idempotency_key=staged["idempotency_key"],
                        interaction_id=iid or "",
                    )
                else:
                    out = await self.bank_repo.apply_debit_card_action(
                        cif_id=cif_id,
                        card_id=staged["card_id"],
                        action_type=staged["action_type"],
                        idempotency_key=staged["idempotency_key"],
                        interaction_id=iid or "",
                        block_mode=staged.get("block_mode"),
                        reason=staged.get("reason"),
                        channel=staged.get("channel"),
                        enabled=(staged.get("enabled") == "1") if "enabled" in staged else None,
                    )
                await self._log(session_id, "ACTION_COMMITTED", {"receipt_id": out.get("receipt_id"), "card_last4": staged.get("card_last4")})
            except Exception:
                await self._log(session_id, "ACTION_FAILED", {"card_last4": staged.get("card_last4")})
                raise
            finally:
                await self.fsm.set_state(session_id, SessionState.AUTH_VERIFIED)
        else:
            raise ForbiddenResourceError(f"Unhandled tool '{tool_name}'.", interaction_id=iid)

        await self._log(session_id, "TOOL_EXECUTED", {"tool_name": tool_name, "status": "OK"})
        return redact_dict(out)
