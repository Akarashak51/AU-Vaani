"""Context-aware Dialogue Manager orchestrating Bedrock Converse tool calling + deterministic fallback."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from app.control_plane.errors import (
    AuthLockedError,
    AuthRequiredError,
    CardPermanentlyBlockedError,
    ConfirmationRequiredError,
    ConfirmationRequiresNewTurnError,
    ControlPlaneUnavailableError,
    ForbiddenResourceError,
)
from app.control_plane.fsm import RedisFSM, SessionState, _decode
from app.control_plane.gateway import PolicyGateway
from app.dialogue.agent import BedrockToolAgent
from app.dialogue.formatter import format_direct_reply, format_tool_response
from app.dialogue.language import LangCode, detect_language
from app.dialogue.nlu import _has_word, extract_auth_identifier, parse_utterance
from app.security.confirmation import evaluate_confirmation
from app.security.redactor import redact_text

logger = logging.getLogger("au_vaani.dialogue")
LOW_CONFIDENCE_THRESHOLD = 0.55
MAX_LOW_CONF_STREAK = 2
INTEGRATION_MODE = "SIMULATED_MOCK_BANK"
STAGE_TOOLS = frozenset({
    "stage_debit_card_block",
    "stage_debit_card_unblock",
    "stage_debit_card_channel_toggle",
    "stage_credit_card_block",
})


@dataclass
class DialogueTurnResponse:
    turn_id: int
    interaction_id: str
    state: str
    language: LangCode
    reply_text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    disclaimer_applied: bool = False
    tool_used: str | None = None
    integration_mode: str = INTEGRATION_MODE
    nlu_engine: str = "deterministic_fallback"
    escalated: bool = False
    department: str | None = None
    warning: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "interaction_id": self.interaction_id,
            "state": self.state,
            "language": self.language,
            "reply_text": self.reply_text,
            "citations": self.citations,
            "disclaimer_applied": self.disclaimer_applied,
            "tool_used": self.tool_used,
            "integration_mode": self.integration_mode,
            "nlu_engine": self.nlu_engine,
            "escalated": self.escalated,
            "department": self.department,
            "warning": self.warning,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


class DialogueManager:
    """Routes every caller turn safely through redaction -> BedrockToolAgent (when enabled) -> fallback NLU -> PolicyGateway."""

    def __init__(
        self,
        fsm: RedisFSM,
        gateway: PolicyGateway,
        *,
        llm: Any | None = None,
        use_bedrock: bool = False,
        allow_fallback: bool = True,
    ) -> None:
        self.fsm = fsm
        self.gateway = gateway
        self.allow_fallback = allow_fallback
        self.agent = BedrockToolAgent(llm, fsm, gateway) if (llm is not None and use_bedrock) else None

    async def handle_turn(
        self,
        session_id: str,
        raw_text: str,
        *,
        confidence: float = 1.0,
    ) -> DialogueTurnResponse:
        turn_id = await self.fsm.advance_turn(session_id)
        sess = await self.fsm.get_session(session_id)
        iid = sess.get("interaction_id", "")
        state = sess.get("state", SessionState.UNVERIFIED.value)
        prev_lang = sess.get("preferred_lang", "auto")
        lang: LangCode = detect_language(raw_text, previous=prev_lang)
        await self.fsm._guard(self.fsm.redis.hset(self.fsm.sess_key(session_id), "preferred_lang", lang))

        # 1. Pre-LLM PII / credential scrubbing
        otp_pending = state == SessionState.OTP_PENDING.value
        red = redact_text(raw_text, otp_pending=otp_pending)
        if red.otp_detected:
            reply = (
                "For your security, please do not speak your OTP aloud — I have masked it. "
                "Enter the 6-digit code in the secure isolated OTP keypad."
                if lang == "en-IN"
                else "Security ke liye kripya OTP bolkar mat batayiye — maine use mask kar diya hai. "
                "Kripya 6-digit OTP secure keypad mein enter kijiye."
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning="SPOKEN_OTP_REDACTED")
        if red.credential_detected:
            reply = (
                "Please never share your PIN, CVV, or password — AU Bank will never ask for them. "
                "I have masked those digits for your protection. How else can I help?"
                if lang == "en-IN"
                else "Kripya apna PIN, CVV ya password kabhi mat batayiye — maine unhe mask kar diya hai. "
                "Main aapki aur kya madad kar sakti hoon?"
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning="SPOKEN_CREDENTIAL_REDACTED")

        # 1b. Spoken auth identifier (before redaction, never logged or passed to LLM)
        _skip_auth_kw = (
            "balance", "transaction", "statement", "बैलेंस", "खाता",
            "fraud", "unauthorized", "unauthorised", "scam", "chargeback", "dispute",
            "agent", "human", "representative", "executive", "manager", "insaan", "transfer",
            "एजेंट", "प्रतिनिधि", "अधिकारी", "कनेक्ट",
        )
        if state in (SessionState.UNVERIFIED.value, SessionState.OTP_PENDING.value) and not any(
            k in raw_text.lower() for k in _skip_auth_kw
        ):
            ident = extract_auth_identifier(raw_text)
            if ident:
                return await self._dispatch_tool(
                    session_id, turn_id, iid, lang, "initiate_simulated_auth", {"identifier": ident}, "[IDENTIFIER_SUPPLIED]"
                )

        clean_text = red.text

        # 2. Low-confidence STT fallback (max 2 retries -> warm escalate)
        if confidence < LOW_CONFIDENCE_THRESHOLD or not clean_text.strip():
            streak = int(await self.fsm._guard(self.fsm.redis.hincrby(self.fsm.sess_key(session_id), "low_conf_streak", 1)))
            if streak >= MAX_LOW_CONF_STREAK:
                esc = await self.gateway.execute(
                    session_id,
                    "escalate_to_human",
                    {"department": "CASA_OPS", "reason": "LOW_CONFIDENCE_FALLBACK"},
                )
                reply, cites, disc = format_tool_response("escalate_to_human", esc, lang)
                return DialogueTurnResponse(
                    turn_id, iid, SessionState.ESCALATED.value, lang, reply,
                    citations=cites, disclaimer_applied=disc, tool_used="escalate_to_human",
                    escalated=True, department=esc.get("department"),
                )
            reply = (
                "Sorry, I didn't catch that clearly. Could you please repeat your request?"
                if lang == "en-IN"
                else "Maaf kijiye, main theek se samajh nahi paayi. Kya aap apni baat dobara bol sakte hain?"
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning="LOW_CONFIDENCE_RETRY")

        await self.fsm._guard(self.fsm.redis.hset(self.fsm.sess_key(session_id), "low_conf_streak", "0"))

        # 3. Primary Path: Real Amazon Bedrock Converse Tool-Calling Agent
        if self.agent is not None:
            try:
                ares = await self.agent.run_turn(session_id=session_id, clean_user_text=clean_text, language=lang)
                new_state = (await self.fsm.get_session(session_id)).get("state", state)
                return DialogueTurnResponse(
                    turn_id=turn_id,
                    interaction_id=iid,
                    state=new_state,
                    language=lang,
                    reply_text=ares.reply_text,
                    citations=ares.citations,
                    disclaimer_applied=ares.disclaimer_applied,
                    tool_used=ares.tool_used,
                    nlu_engine="bedrock_converse",
                    escalated=ares.escalated,
                    department=ares.department,
                    warning=ares.warning,
                    input_tokens=ares.input_tokens,
                    output_tokens=ares.output_tokens,
                )
            except Exception as exc:
                logger.warning("Bedrock Converse call failed (%s); allow_fallback=%s", exc, self.allow_fallback)
                if not self.allow_fallback:
                    return DialogueTurnResponse(
                        turn_id, iid, state, lang,
                        "The AI reasoning service is temporarily unavailable. Would you like me to transfer you to a human agent?",
                        nlu_engine="bedrock_error",
                        warning="BEDROCK_UNAVAILABLE",
                    )

        # 4. Deterministic Fallback Path
        if state == SessionState.ACTION_STAGED.value:
            stage_data = _decode(await self.fsm._guard(self.fsm.redis.hgetall(self.fsm.stage_key(session_id)))) or {}
            token = stage_data.get("confirm_token", "")
            conf = evaluate_confirmation(clean_text)
            if conf.confirmed and token:
                try:
                    out = await self.gateway.execute(
                        session_id,
                        "commit_staged_action",
                        {"confirm_token": token},
                        caller_utterance=clean_text,
                    )
                    reply, cites, disc = format_tool_response("commit_staged_action", out, lang)
                    new_state = (await self.fsm.get_session(session_id)).get("state", SessionState.AUTH_VERIFIED.value)
                    return DialogueTurnResponse(turn_id, iid, new_state, lang, reply, cites, disc, "commit_staged_action")
                except (ConfirmationRequiredError, ConfirmationRequiresNewTurnError) as exc:
                    return DialogueTurnResponse(turn_id, iid, state, lang, exc.message, warning=exc.code)

            parsed_staged = parse_utterance(clean_text, state=state)
            if parsed_staged.tool_name in (*STAGE_TOOLS, "escalate_to_human"):
                return await self._dispatch_tool(session_id, turn_id, iid, lang, parsed_staged.tool_name, parsed_staged.args, clean_text)

            _cancel_tokens = {"cancel", "abort", "no", "nahi", "nahin", "mat", "rehne do", "नहीं", "मत"}
            _clean_low = clean_text.lower()
            if conf.matched_veto in _cancel_tokens or _has_word(_clean_low, "cancel", "abort", "rehne do", "nahi", "nahin", "नहीं"):
                out = await self.gateway.execute(session_id, "cancel_staged_action", {})
                reply, cites, disc = format_tool_response("cancel_staged_action", out, lang)
                return DialogueTurnResponse(turn_id, iid, SessionState.AUTH_VERIFIED.value, lang, reply, cites, disc, "cancel_staged_action")

            reply = (
                "I did not get a clear confirmation, so no change was made. Please say 'yes, confirm' to proceed or 'cancel' to abort."
                if lang == "en-IN"
                else "Clear confirmation nahi mila, isliye koi change nahi kiya gaya. Proceed karne ke liye 'haan, confirm' ya rokne ke liye 'cancel' boliye."
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning="CONFIRMATION_AMBIGUOUS")

        slots = await self.fsm.get_slots(session_id)
        disambig_args: dict[str, Any] = {}
        if slots.get("disambiguation_args_json"):
            try:
                disambig_args = json.loads(slots["disambiguation_args_json"])
            except json.JSONDecodeError:
                disambig_args = {}

        parsed = parse_utterance(
            clean_text,
            state=state,
            disambiguation_pending=(slots.get("disambiguation_pending") == "1"),
            disambiguation_tool=slots.get("disambiguation_tool") or None,
            disambiguation_args=disambig_args,
            active_fd_last4=slots.get("active_fd_last4"),
        )
        if parsed.direct_reply_key:
            reply = format_direct_reply(parsed.direct_reply_key, lang, parsed.direct_reply_meta)
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning=parsed.direct_reply_key)
        if parsed.is_greeting:
            reply = (
                "Hello! I'm AU Vaani. You can ask about products, interest rates, account balances, or card controls."
                if lang == "en-IN"
                else "Namaste! Main AU Vaani hoon. Aap products, interest rates, account balance, ya card controls ke baare mein pooch sakte hain."
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply)
        if parsed.is_farewell:
            reply = (
                "Thank you for calling AU Vaani. Have a great day!"
                if lang == "en-IN"
                else "AU Vaani par call karne ke liye dhanyawad. Aapka din shubh ho!"
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply)
        if parsed.tool_name is None:
            reply = (
                "I can help with product info, interest rates, balances, transactions, FD maturity, loans, credit cards, debit card controls, or connect you to a human agent. What would you like to do?"
                if lang == "en-IN"
                else "Main product details, interest rates, balance, transactions, FD maturity, loans, credit card, ya debit card controls mein madad kar sakti hoon — ya aapko agent se connect kar sakti hoon. Aap kya karna chahenge?"
            )
            return DialogueTurnResponse(turn_id, iid, state, lang, reply, warning="INTENT_UNMATCHED")

        return await self._dispatch_tool(session_id, turn_id, iid, lang, parsed.tool_name, parsed.args, clean_text)

    async def _dispatch_tool(
        self,
        session_id: str,
        turn_id: int,
        iid: str,
        lang: LangCode,
        tool_name: str,
        args: dict[str, Any],
        clean_text: str,
    ) -> DialogueTurnResponse:
        try:
            out = await self.gateway.execute(session_id, tool_name, args, caller_utterance=clean_text)
        except AuthRequiredError:
            reply = (
                "To access your personal account details or card actions, please share your registered 10-digit mobile number or CIF ID to start simulated verification."
                if lang == "en-IN"
                else "Aapki personal account details ya card service ke liye pehle verification zaroori hai. Kripya apna registered 10-digit mobile number ya CIF ID batayiye."
            )
            return DialogueTurnResponse(turn_id, iid, SessionState.UNVERIFIED.value, lang, reply, tool_used=tool_name, warning="AUTH_REQUIRED")
        except AuthLockedError as exc:
            return DialogueTurnResponse(turn_id, iid, SessionState.AUTH_LOCKED.value, lang, exc.message, tool_used=tool_name, warning="AUTH_LOCKED")
        except CardPermanentlyBlockedError as exc:
            cur = (await self.fsm.get_session(session_id)).get("state", SessionState.AUTH_VERIFIED.value)
            return DialogueTurnResponse(turn_id, iid, cur, lang, exc.message, tool_used=tool_name, warning="CARD_PERMANENTLY_BLOCKED")
        except ForbiddenResourceError as exc:
            cur = (await self.fsm.get_session(session_id)).get("state", SessionState.UNVERIFIED.value)
            return DialogueTurnResponse(turn_id, iid, cur, lang, exc.message, tool_used=tool_name, warning="FORBIDDEN_RESOURCE")
        except ControlPlaneUnavailableError as exc:
            return DialogueTurnResponse(turn_id, iid, "DEGRADED", lang, exc.message, tool_used=tool_name, warning="CONTROL_PLANE_UNAVAILABLE")

        if tool_name in STAGE_TOOLS and out.get("staged"):
            await self.fsm.mark_readback_sent(session_id)

        reply, cites, disc = format_tool_response(tool_name, out, lang)
        new_state = (await self.fsm.get_session(session_id)).get("state", SessionState.UNVERIFIED.value)
        return DialogueTurnResponse(
            turn_id=turn_id,
            interaction_id=iid,
            state=new_state,
            language=lang,
            reply_text=reply,
            citations=cites,
            disclaimer_applied=disc,
            tool_used=tool_name,
            nlu_engine="deterministic_fallback",
            escalated=(tool_name == "escalate_to_human"),
            department=out.get("department") if tool_name == "escalate_to_human" else None,
        )
