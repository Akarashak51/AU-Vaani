"""Deterministic multilingual fallback NLU (EN / Devanagari HI / Hinglish).

Used when Amazon Bedrock Converse tool calling is disabled or offline (`USE_BEDROCK_LLM=false`
or no AWS credentials in `auto` mode), and as a safety reference layer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?([6-9]\d{9})(?!\d)")
_CIF_RE = re.compile(r"\b(CIF[0-9A-Z]{3,12})\b", re.IGNORECASE)
_TENURE_YR_RE = re.compile(r"\b(\d+)\s*(?:year|years|yr|yrs|saal|साल|वर्ष)\b", re.IGNORECASE)
_TENURE_WORD_YR_RE = re.compile(r"\b(one|two|three|four|five)\s+(?:year|years)\b", re.IGNORECASE)
_TENURE_HI_YR = {"एक साल": 365, "दो साल": 730, "तीन साल": 1095, "पांच साल": 1825, "पाँच साल": 1825}
_TENURE_DAY_RE = re.compile(r"\b(\d+)\s*(?:day|days|din|दिन)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(
    r"(?:₹|rs\.?|inr|rupees?|रुपये)?\s*([\d,]+(?:\.\d{1,2})?)\s*(lakh|lakhs|lac|लाख|k|thousand|हज़ार|हजार)?",
    re.IGNORECASE,
)
_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

_CORRECTION_SPLIT_RE = re.compile(
    r"(?:(?:—|--|\.\.\.|[.,;!?])\s*)?(?:\b(?:sorry|i meant|actually|instead|wait|nahi|nahin)\b|नहीं|माफ\s+कीजिए)\s*,?\s*(?:i meant\s+|sorry\s*,?\s*)?",
    re.IGNORECASE,
)

_KEYWORDED_LAST4_RE = re.compile(
    r"(?:ending(?:\s+(?:in|with))?|last\s*(?:4|four)(?:\s+digits)?(?:\s+(?:are|is))?|number|no\.?|wala|wali|wale|meant|only|card|account|खाता|कार्ड)\s*(\d{4})\b"
    r"|\b(\d{4})\s*(?:wala|wali|wale|पर|वाले|वाला)",
    re.IGNORECASE,
)
_BARE_LAST4_RE = re.compile(r"(?<!\d)(\d{4})(?!\d)")
_YEARS = frozenset({"2024", "2025", "2026", "2027", "2028", "2029", "2030"})


@lru_cache(maxsize=512)
def _word_re(word: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9\u0900-\u097F]){re.escape(word)}(?![a-z0-9\u0900-\u097F])")


def _has_word(text: str, *words: str) -> bool:
    """Whole-word/whole-phrase check across Latin and Devanagari scripts (never matches substrings)."""
    return any(_word_re(w).search(text) for w in words)


@dataclass
class ParsedIntent:
    tool_name: str | None
    args: dict[str, Any] = field(default_factory=dict)
    is_greeting: bool = False
    is_farewell: bool = False
    direct_reply_key: str | None = None
    direct_reply_meta: dict[str, Any] = field(default_factory=dict)


def extract_auth_identifier(text: str) -> str | None:
    """Mobile number or CIF ID spoken by the caller (run BEFORE PII redaction, never logged raw)."""
    raw = (text or "").strip()
    cif_m = _CIF_RE.search(raw)
    if cif_m:
        return cif_m.group(1).upper()
    mob_m = _MOBILE_RE.search(raw)
    return mob_m.group(1) if mob_m else None


def _extract_account_type(low: str) -> str | None:
    mapping = {
        "bsbda": "BSBDA",
        "vikaas": "Vikaas",
        "digital": "Digital",
        "value": "Value",
        "platinum": "Platinum",
        "royale": "Royale",
    }
    for key, canon in mapping.items():
        if _word_re(key).search(low):
            return canon
    return None


def _focus_corrected_clause(text: str) -> str:
    parts = [p.strip() for p in _CORRECTION_SPLIT_RE.split(text) if p and p.strip()]
    return parts[-1] if len(parts) > 1 else text.strip()


def _has_correction(text: str) -> bool:
    return len([p for p in _CORRECTION_SPLIT_RE.split(text) if p and p.strip()]) > 1


def _extract_last4(text: str) -> str | None:
    """Extract 4-digit account/card suffix, prioritizing the self-corrected tail clause."""
    if _has_correction(text):
        tail = _focus_corrected_clause(text)
        if not any(c in tail.lower() for c in ("₹", "rs", "inr", "rupee", "रुपये")):
            m_tail = [m.group(1) for m in _BARE_LAST4_RE.finditer(tail) if m.group(1) not in _YEARS]
            if m_tail:
                return m_tail[-1]

    matches = [
        (m.group(1) or m.group(2))
        for m in _KEYWORDED_LAST4_RE.finditer(text)
        if (m.group(1) or m.group(2)) not in _YEARS
    ]
    if matches:
        return matches[-1]

    if len(re.findall(r"[A-Za-z0-9\u0900-\u097F]+", text)) <= 4:
        bare = [m.group(1) for m in _BARE_LAST4_RE.finditer(text) if m.group(1) not in _YEARS]
        if bare:
            return bare[-1]
    return None


def _extract_rupee_amount(text: str) -> float | None:
    for m in _AMOUNT_RE.finditer(text):
        full = m.group(0).strip().lower()
        num_s = (m.group(1) or "").replace(",", "")
        unit = (m.group(2) or "").lower()
        if not num_s:
            continue
        has_cue = any(c in full for c in ("₹", "rs", "inr", "rupee", "रुपये")) or bool(unit)
        if not has_cue:
            continue
        val = float(num_s)
        if unit in {"lakh", "lakhs", "lac", "लाख"}:
            val *= 100_000
        elif unit in {"k", "thousand", "हज़ार", "हजार"}:
            val *= 1_000
        return val
    return None


def _detect_channel(low: str) -> str | None:
    if _has_word(low, "ecom", "e-com", "ecommerce", "e-commerce", "online", "ऑनलाइन"):
        return "ECOM"
    if _has_word(low, "pos", "merchant", "swipe", "दुकान", "पीओएस"):
        return "POS"
    if _has_word(low, "atm", "एटीएम") or "cash withdrawal" in low:
        return "ATM"
    return None


def _detect_product_type(low: str) -> str:
    if _has_word(low, "fd", "fixed deposit", "term deposit", "एफडी"):
        return "FIXED_DEPOSIT"
    if _has_word(low, "rd", "recurring deposit"):
        return "RECURRING_DEPOSIT"
    if _has_word(low, "home loan", "housing loan", "होम लोन"):
        return "HOME_LOAN"
    if _has_word(low, "personal loan", "पर्सनल लोन"):
        return "PERSONAL_LOAN"
    if _has_word(low, "vehicle loan", "car loan", "two wheeler"):
        return "VEHICLE_LOAN"
    if _has_word(low, "gold loan", "गोल्ड लोन"):
        return "GOLD_LOAN"
    if _has_word(low, "credit card", "क्रेडिट कार्ड"):
        return "CREDIT_CARD"
    if _has_word(low, "debit card", "डेबिट कार्ड"):
        return "DEBIT_CARD_FEE"
    if _has_word(low, "neft", "imps", "rtgs"):
        return "REMITTANCE_FEE"
    if _has_word(low, "locker", "लॉकर"):
        return "LOCKER"
    return "SAVINGS"


def _extract_tenure_days(low: str) -> int | None:
    for phrase, days in _TENURE_HI_YR.items():
        if phrase in low:
            return days
    if (ym := _TENURE_YR_RE.search(low)):
        return int(ym.group(1)) * 365
    if (wm := _TENURE_WORD_YR_RE.search(low)):
        return _WORD_NUM[wm.group(1).lower()] * 365
    if (dm := _TENURE_DAY_RE.search(low)):
        return int(dm.group(1))
    return None


def _is_card_block_negated(low: str) -> bool:
    if any(
        p in low
        for p in (
            "don't block", "dont block", "do not block", "wait, don't block", "not block",
            "block mat", "block nahi", "block nahin", "block मत", "block नहीं", "ब्लॉक मत", "ब्लॉक नहीं",
            "mat karna block", "before you disable", "कुछ बंद करने से पहले",
        )
    ):
        if any(k in low for k in ("temporary", "temporarily", "अस्थायी")) and any(
            k in low for k in ("kar do", "kijiye", "please", "block it", "कर दो", "कर दीजिए", "can you")
        ):
            return False
        return True
    return False


def _is_permanent_negated(low: str) -> bool:
    return any(
        p in low
        for p in (
            "permanently block mat", "permanent block mat", "permanently mat", "permanent mat",
            "not permanent", "don't permanently", "dont permanently", "do not permanently",
            "permanent nahi", "permanently nahi", "permanent नहीं", "permanently मत", "स्थायी रूप से बंद मत",
        )
    )


def _is_card_status_question(raw: str, low: str) -> bool:
    if any(
        p in low
        for p in (
            "are pos", "are ecom", "are online", "are atm",
            "is pos", "is ecom", "is online", "is atm", "is my debit card", "is my card",
            "currently enabled", "currently disabled", "which transactions are",
            "before you disable", "can i use my debit card internationally",
            "can i use my card", "getting declined", "decline हो रहा",
            "बंद हैं", "चालू हैं", "enabled हैं", "disabled हैं", "कौन-कौन से transactions enabled",
            "कुछ बंद करने से पहले", "tell me which card", "किस card की बात",
        )
    ):
        return True
    if raw.strip().endswith("?") and low.startswith(("are ", "is ", "क्या ", "kya ")) and not any(
        x in low for x in ("inactive", "पुराना", "salary", "refund", "credited")
    ) and (
        _has_word(low, "card", "कार्ड", "debit card", "credit card", "डेबिट कार्ड", "क्रेडिट कार्ड")
        or _detect_channel(low) is not None
    ):
        if not any(cmd in low for cmd in ("can you block", "can you disable", "can you enable", "कर सकते हैं", "कर दीजिए", "कर दो")):
            return True
    return False


def parse_utterance(
    text: str,
    *,
    state: str = "UNVERIFIED",
    disambiguation_pending: bool = False,
    disambiguation_tool: str | None = None,
    disambiguation_args: dict[str, Any] | None = None,
    active_fd_last4: str | None = None,
) -> ParsedIntent:
    raw = (text or "").strip().replace("\u2019", "'").replace("\u2018", "'")
    low = raw.lower()
    focused = _focus_corrected_clause(raw)
    flow = focused.lower()

    # 1. Explicit fraud / unrecognized charge / failed ATM / double debit / escalation
    if any(
        k in low
        for k in (
            "fraud", "unauthorized", "unauthorised", "scam", "chargeback", "dispute",
            "don't recognise", "dont recognise", "don't recognize", "dont recognize",
            "recognise nahi", "recognize nahi", "जो मैंने नहीं किया", "charged twice",
            "दो बार कटे", "did not dispense cash", "cash नहीं निकला", "merchant says payment failed",
            "payment fail हो गया", "फ्रॉड", "धोखाधड़ी",
        )
    ):
        return ParsedIntent("escalate_to_human", {"department": "CARDS_AND_FRAUD", "reason": "UNAUTHORIZED_OR_DISPUTED_TRANSACTION"})

    if any(
        k in low
        for k in (
            "human", "agent", "representative", "executive", "manager", "insaan", "transfer",
            "connect me to someone", "someone who can help", "talk to someone", "speak to someone",
            "not understanding my issue", "समझ नहीं पा रहे", "किसी से बात", "मदद कर सके",
            "एजेंट", "प्रतिनिधि", "अधिकारी", "कनेक्ट कर दीजिए", "बात कराइए",
        )
    ) or re.search(r"किसी.{0,20}(?:connect|कनेक्ट|बात)", low):
        dept = "LOANS_AND_EMI" if _has_word(low, "loan", "emi", "लोन", "ऋण", "किस्त") else (
            "CARDS_AND_FRAUD" if _has_word(low, "card", "कार्ड") else (
                "WEALTH_INSURANCE_MF" if any(k in low for k in ("mutual fund", "insurance", "wealth")) else "CASA_OPS"
            )
        )
        return ParsedIntent("escalate_to_human", {"department": dept, "reason": "CUSTOMER_REQUEST"})

    if any(k in low for k in ("close my account", "account closure", "kyc update", "update kyc")):
        return ParsedIntent("escalate_to_human", {"department": "CASA_OPS", "reason": "UNSUPPORTED_SERVICE_REQUEST"})
    if any(k in low for k in ("loan restructur", "moratorium")):
        return ParsedIntent("escalate_to_human", {"department": "LOANS_AND_EMI", "reason": "LOAN_RESTRUCTURING"})

    # 2. Disambiguation follow-up reply (preserves pending tool: balance / last_transactions / search_transactions)
    if disambiguation_pending:
        acct_type = _extract_account_type(low)
        last4 = _extract_last4(raw)
        if acct_type or last4:
            target_tool = disambiguation_tool or "get_savings_balance"
            saved_args = dict(disambiguation_args or {})
            saved_args["account_type_hint"] = acct_type
            saved_args["account_last4_hint"] = last4
            return ParsedIntent(target_tool, saved_args)

    # 3. Negated actions — MUST NEVER stage a card block/channel toggle/payment/FD closure
    if any(k in low for k in ("don't close the fd", "dont close the fd", "do not close the fd", "fd बंद नहीं करनी")) or re.search(
        r"premature(?:ly)?[\s-]{0,3}(?:\w+\s+){0,3}(?:withdraw|clos)", low
    ):
        return ParsedIntent("search_product_kb", {"query": "fixed deposit premature closure withdrawal penalty charges", "category": "CASA_TD"})

    if any(k in low for k in ("break this fd", "break my fd", "fd आज तोड़", "fd तोड़", "close fd early", "before maturity", "maturity से पहले")):
        if any(k in low for k in ("which fd", "कौन सी fd", "more flexibility", "flexible")):
            return ParsedIntent("recommend_product", {"need": "flexible callable fixed deposit before maturity withdrawal", "category": "CASA_TD"})
        return ParsedIntent(None, direct_reply_key="FD_PREMATURE_QUOTE")

    if any(k in low for k in ("foreclosure amount", "amount required to close the loan", "loan बंद करने का amount", "repay my loan early", "loan जल्दी बंद")):
        return ParsedIntent(None, direct_reply_key="LOAN_FORECLOSURE_UNAVAILABLE", direct_reply_meta={"department": "LOANS_AND_EMI"})

    if _is_card_block_negated(low):
        if any(k in low for k in ("which card", "किस card", "currently enabled", "कौन-कौन से transactions enabled", "before you disable", "कुछ बंद करने से पहले")):
            if _has_word(low, "credit card", "क्रेडिट कार्ड"):
                return ParsedIntent("get_credit_card_summary", {})
            return ParsedIntent("get_debit_card_status", {"card_last4_hint": _extract_last4(raw)})
        return ParsedIntent(None, direct_reply_key="ACTION_NOT_TAKEN")

    # 4. Interrogative card status questions MUST read status, NEVER stage a toggle
    is_credit = _has_word(low, "credit card", "क्रेडिट कार्ड")
    if _has_word(low, "international", "विदेश", "abroad") and _has_word(low, "card", "कार्ड", "debit", "credit", "online", "ऑनलाइन"):
        return ParsedIntent(None, direct_reply_key="INTERNATIONAL_SUBTOGGLE_UNAVAILABLE", direct_reply_meta={"department": "CARDS_AND_FRAUD"})
    if _has_word(low, "contactless") and _has_word(low, "card", "कार्ड", "debit", "disable", "बंद"):
        return ParsedIntent(None, direct_reply_key="CONTACTLESS_UNAVAILABLE", direct_reply_meta={"department": "CARDS_AND_FRAUD"})

    if _is_card_status_question(raw, low):
        if is_credit:
            return ParsedIntent("get_credit_card_summary", {})
        return ParsedIntent("get_debit_card_status", {"card_last4_hint": _extract_last4(raw)})

    # 5. Card UNBLOCK (temporarily blocked debit card)
    if any(k in low for k in ("unblock", "temporarily blocked", "enable it again", "दोबारा चालू", "अनब्लॉक")):
        if _has_word(low, "card", "कार्ड", "debit", "block", "blocked"):
            return ParsedIntent("stage_debit_card_unblock", {"card_last4_hint": _extract_last4(raw)})

    # 6. Controlled card BLOCK (BEFORE channel toggle so "retained by an ATM, block it" blocks the CARD)
    atm_retained = any(k in low for k in ("retained by an atm", "retained by atm", "stuck in atm", "stuck in an atm", "swallowed", "atm में फँस", "atm में फंस"))
    block_requested = (
        atm_retained
        or _has_word(flow, "block", "ब्लॉक")
        or any(k in low for k in ("card is missing", "card नहीं मिल रहा", "card is lost", "card खो गया", "lost my wallet", "wallet खो गया", "card stolen", "कार्ड चोरी"))
    )
    corrected_to_channel = _has_correction(raw) and _detect_channel(flow) is not None and not _has_word(flow, "block", "ब्लॉक") and not atm_retained

    if block_requested and not corrected_to_channel and (_has_word(low, "card", "कार्ड", "debit", "credit", "wallet") or atm_retained):
        if _is_permanent_negated(low) or _has_word(low, "temporary", "temporarily", "अस्थायी", "not sure whether the card is inside", "पता नहीं card उसमें है या नहीं"):
            mode = "TEMPORARY"
        elif _has_word(flow, "permanent", "permanently", "hamesha", "lost", "stolen", "chori", "खो गया", "चोरी") or atm_retained:
            mode = "PERMANENT"
        else:
            mode = "TEMPORARY"
        if is_credit:
            return ParsedIntent("stage_credit_card_block", {"card_last4_hint": _extract_last4(raw), "block_mode": mode, "reason": raw[:160]})
        dargs: dict[str, Any] = {"card_last4_hint": _extract_last4(raw), "block_mode": mode, "reason": raw[:160]}
        explicit_debit = _has_word(low, "debit", "डेबिट", "atm") or atm_retained
        if not explicit_debit and not dargs["card_last4_hint"]:
            dargs["card_kind_unspecified"] = True  # gateway asks debit-vs-credit when the caller holds both
        return ParsedIntent("stage_debit_card_block", dargs)

    # 7. Controlled debit card CHANNEL toggle (ECOM / POS / ATM)
    channel = _detect_channel(flow)
    has_toggle_off = _has_word(flow, "band", "off", "disable", "stop", "lock", "बंद")
    has_toggle_on = _has_word(flow, "chalu", "on", "enable", "activate", "चालू")
    if channel and (has_toggle_off or has_toggle_on) and not _has_word(low, "fd", "fixed deposit", "account", "loan"):
        enabled = has_toggle_on and not has_toggle_off
        return ParsedIntent(
            "stage_debit_card_channel_toggle",
            {"card_last4_hint": _extract_last4(raw), "channel": channel, "enabled": enabled},
        )

    # 8. Auth identifier supplied directly while UNVERIFIED / OTP_PENDING
    cif_m = _CIF_RE.search(raw)
    mob_m = _MOBILE_RE.search(raw)
    if state in {"UNVERIFIED", "OTP_PENDING"} and (cif_m or mob_m):
        ident = cif_m.group(1) if cif_m else mob_m.group(1)
        if not _has_word(low, "balance", "transaction", "statement", "बैलेंस", "खाता"):
            return ParsedIntent("initiate_simulated_auth", {"identifier": ident})

    # 9. Honest unavailable-field disclosures for fields absent from the 30-col mock Excel
    if any(k in low for k in ("available balance is lower", "available balance कम")):
        return ParsedIntent(None, direct_reply_key="HOLD_REASON_UNAVAILABLE", direct_reply_meta={"department": "CASA_OPS"})
    if any(k in low for k in ("lounge visits do i have left", "lounge visits बाकी")):
        return ParsedIntent(None, direct_reply_key="LOUNGE_COUNT_UNAVAILABLE", direct_reply_meta={"department": "CARDS_AND_FRAUD"})
    if any(k in low for k in ("emi has increased", "emi बढ़ गई", "emi still failed", "emi fail हो गई", "bounce charge", "late-payment")):
        return ParsedIntent(None, direct_reply_key="EMI_DIAGNOSTIC_UNAVAILABLE", direct_reply_meta={"department": "LOANS_AND_EMI"})
    if any(k in low for k in ("renew automatically", "अपने आप renew")):
        return ParsedIntent("search_product_kb", {"query": "fixed deposit auto renewal maturity instructions", "category": "CASA_TD"})
    if any(k in low for k in ("which one is my salary account", "मेरा salary account कौन सा")):
        return ParsedIntent("list_savings_accounts", {})
    if any(k in low for k in ("minimum balance am i supposed", "minimum balance कितना रखना", "required balance maintain")):
        return ParsedIntent("get_official_rate", {"product_type": "SAVINGS", "customer_segment": "GENERAL"})
    if any(k in low for k in ("why was i charged an annual fee", "annual fee क्यों लगी")):
        return ParsedIntent("get_official_rate", {"product_type": "CREDIT_CARD", "customer_segment": "GENERAL"})

    personal_cue = any(k in low for k in (" my ", "my ", "mera ", "meri ", "mere ", "मेरा", "मेरी", "मेरे", "am i", "mujhe kitna", "deducted", "kata", "कटा", "i think", "did i", "मैंने"))
    if (any(k in low for k in ("minimum balance", "average monthly balance", "न्यूनतम बैलेंस", "minimum balance")) or _has_word(low, "amb", "aqb")) and not personal_cue:
        return ParsedIntent("search_product_kb", {"query": raw, "category": "CASA_TD"})
    if any(k in low for k in ("tax saver", "tax-saver", "tax saving", "80c")) or (
        "limit" in low and any(k in low for k in ("atm", "withdrawal", "pos", "daily")) and _has_word(low, "debit card", "card", "डेबिट कार्ड")
    ):
        return ParsedIntent("search_product_kb", {"query": raw, "category": "CASA_TD"})

    # 10. Multi-turn FD maturity payout (held-to-maturity only)
    if any(
        k in low
        for k in (
            "how much will i receive", "how much money will i receive", "kitna milega", "kitne milenge",
            "कितने पैसे मिलेंगे", "कितना मिलेगा", "payout", "maturity amount", "maturity value",
        )
    ) or ("maturity" in low and not any(k in low for k in ("balance", "detail", "details", "when does", "date", "कब mature", "renew", "before"))):
        return ParsedIntent("calculate_fd_maturity", {"fd_ref_last4": active_fd_last4})

    # 11. Personal FD rate vs. public official interest rates lookup
    if any(k in low for k in ("interest rate am i getting", "मुझे कितना interest मिल रहा")):
        return ParsedIntent("get_fd_details", {})
    if any(
        k in low
        for k in (
            "interest rate", "rate of interest", "rates", "fd rate", "savings rate", "byaj", "kitna percent", "ब्याज दर",
            "ब्याज कितना", "best fd rate", "interest on", "interest for", "rate on", "rate for", "processing fee",
            "processing charge", "annual fee", "joining fee", "locker rent", "cash advance", "late payment", "late fee",
            "forex", "markup", "replacement fee", "kitna interest", "interest kitna",
        )
    ):
        ptype = _detect_product_type(low)
        seg = "SENIOR_CITIZEN" if ("senior" in low or "वरिष्ठ" in low) else "GENERAL"
        return ParsedIntent("get_official_rate", {"product_type": ptype, "customer_segment": seg, "tenure_days": _extract_tenure_days(low)})

    # 12. Needs-based product recommendations
    if any(
        k in low
        for k in (
            "zero balance", "zero-balance", "cannot maintain a monthly balance", "monthly balance maintain नहीं",
            "lounge access", "recommend", "suggest", "best card", "better benefits", "offers benefits",
            "बेहतर benefits", "suitable रहेगा", "kaunsa account", "which account would suit",
            "कौन सा account सही", "salary account is suitable", "suitable for me",
            "what deposit options", "deposit options available", "what fd options", "fd options available",
        )
    ):
        cat = "ASSETS" if _has_word(low, "loan", "लोन") else ("MF_INS_3IN1" if any(k in low for k in ("mutual fund", "insurance")) else "CASA_TD")
        return ParsedIntent("recommend_product", {"need": raw, "category": cat})

    # 13. Financial / relationship summary
    if any(
        k in low
        for k in (
            "across my savings accounts and fds", "savings accounts और fds में कुल",
            "total deposits", "highest balance", "सबसे ज्यादा balance", "financial summary",
            "coming up in the next seven days", "अगले सात दिनों में",
        )
    ):
        return ParsedIntent("get_financial_summary", {})
    if any(k in low for k in ("relationship summary", "portfolio summary", "all products", "all the products", "जितने भी products", "summary", "inactive account", "पुराना account")):
        return ParsedIntent("get_relationship_summary", {})

    # 14. Both / all savings accounts separately
    if any(k in low for k in ("both accounts", "all accounts", "दोनों का balance", "सभी accounts", "separately", "अलग-अलग")) and not _has_word(low, "loan", "fd", "लोन"):
        return ParsedIntent("list_all_savings_balances", {})

    # 15. Filtered transaction search
    is_txn_search = any(
        k in low
        for k in (
            "salary credited", "salary credit", "refund", "through upi", "upi से",
            "transactions above", "से ज्यादा के सभी transactions", "last debit", "last credit",
            "credited from", "पैसा credit", "was the transaction successful", "successful हुआ था",
            "has the other person received", "what was that", "किस चीज के कटे", "money was deducted",
            "कटे थे", "minimum-balance charge was deducted", "charge कटा है",
        )
    )
    if is_txn_search:
        args: dict[str, Any] = {"all_accounts": True, "limit": 5}
        if any(k in low for k in ("debit", "deducted", "spent", "खर्च", "कटे", "paid")):
            args["txn_type"] = "DEBIT"
        elif any(k in low for k in ("credit", "credited", "salary", "refund")):
            args["txn_type"] = "CREDIT"
        for kw in ("salary", "refund", "upi", "neft", "imps", "atm", "dividend", "restaurant", "rajesh"):
            if kw in low:
                args["keyword"] = kw
                break
        amt = _extract_rupee_amount(raw)
        if amt is not None:
            if any(k in low for k in ("above", "over", "more than", "greater", "ज्यादा")):
                args["min_amount"] = amt
            else:
                args["approx_amount"] = amt
        if "last debit" in low or "last credit" in low:
            args["limit"] = 1
        if "seven days" in low or "सात दिनों" in low or "this week" in low or "इस हफ्ते" in low:
            args["days"] = 7
        return ParsedIntent("search_transactions", args)

    # 16. Standard authenticated banking reads
    if any(k in low for k in ("transaction", "transactions", "statement", "mini statement", "history", "लेन-देन", "ट्रांजैक्शन", "स्टेटमेंट")):
        return ParsedIntent(
            "get_last_transactions",
            {"account_type_hint": _extract_account_type(low), "account_last4_hint": _extract_last4(raw), "limit": 5},
        )
    if _has_word(low, "balance", "paisa", "paise", "khata", "बैलेंस", "पैसे", "खाता", "खाते", "बकाया") and not _has_word(low, "fd", "fixed deposit", "loan", "credit card", "एफडी", "लोन", "क्रेडिट कार्ड", "emi"):
        return ParsedIntent(
            "get_savings_balance",
            {"account_type_hint": _extract_account_type(low), "account_last4_hint": _extract_last4(raw)},
        )
    if any(k in low for k in ("list accounts", "my accounts", "kitne account", "मेरे खाते", "account variant", "variant याद नहीं")):
        return ParsedIntent("list_savings_accounts", {})
    if any(k in low for k in ("fd", "fixed deposit", "fds", "एफडी")) and (
        state in {"AUTH_VERIFIED", "ACTION_STAGED"}
        or any(k in low for k in ("my ", "mera ", "meri ", "मेरी ", "मैंने ", "when does", "कब mature", "still active", "maturing first"))
    ):
        return ParsedIntent("get_fd_details", {})
    if _has_word(low, "loan", "emi", "emis", "लोन", "ऋण", "किस्त") and (
        state in {"AUTH_VERIFIED", "ACTION_STAGED"}
        or any(k in low for k in ("my ", "mera ", "meri ", "मेरे ", "मेरी ", "due", "paid", "left", "outstanding", "बाकी"))
    ):
        return ParsedIntent("get_loan_emi_details", {})
    if is_credit and (
        state in {"AUTH_VERIFIED", "ACTION_STAGED"}
        or any(k in low for k in ("my ", "mera ", "मेरे ", "मेरा ", "outstanding", "limit", "bill", "due", "pay on my credit card", "statement"))
    ):
        return ParsedIntent("get_credit_card_summary", {})
    if _has_word(low, "debit card", "डेबिट कार्ड") and any(k in low for k in ("status", "ecom", "pos", "atm", "tier", "details", "connected", "linked", "कौन सा debit card")):
        return ParsedIntent("get_debit_card_status", {"card_last4_hint": _extract_last4(raw)})
    if any(k in low for k in ("minimum amount due", "total amount due", "credit limit", "outstanding amount has not changed", "outstanding amount अभी भी कम नहीं", "अगली emi", "next emi")):
        if "emi" in low:
            return ParsedIntent("get_loan_emi_details", {})
        return ParsedIntent("get_credit_card_summary", {})

    # 17. General KB Q&A
    if any(k in low for k in ("bsbda", "vikaas", "fixed deposit", "term deposit", "home loan", "personal loan", "mutual fund", "insurance", "3-in-1", "eligibility", "fixed for everyone", "benefits do i get")):
        cat = "ASSETS" if _has_word(low, "loan", "लोन") else ("MF_INS_3IN1" if any(k in low for k in ("mutual fund", "insurance", "3-in-1")) else "CASA_TD")
        return ParsedIntent("search_product_kb", {"query": raw, "category": cat})

    # 17b. Catch-all: an unmatched, non-personal product/benefit/charges question is still a KB question (never a dead-end menu).
    _kb_hint = (
        "savings account", "current account", "account", "card", "loan", "deposit", "insurance", "mutual", "demat", "lounge",
        "charges", "benefit", "feature", "eligib", "documents", "kids", "senior citizen", "locker", "nri", "salary", "sip",
        "खाता", "कार्ड", "लोन", "लाउंज", "बीमा", "निवेश", "म्यूचुअल", "डीमैट", "शुल्क", "फायदे", "लाभ",
    )
    if not personal_cue and not _has_word(low, "hello", "hi", "hey", "bye", "thanks") and any(k in low for k in _kb_hint):
        return ParsedIntent("search_product_kb", {"query": raw})

    # 18. Greetings & farewells
    if _has_word(low, "hello", "hi", "hey", "namaste", "namaskar", "नमस्ते", "नमस्कार"):
        return ParsedIntent(None, is_greeting=True)
    if _has_word(low, "bye", "goodbye", "thanks", "thank you", "dhanyawad", "shukriya", "धन्यवाद", "शुक्रिया"):
        return ParsedIntent(None, is_farewell=True)

    return ParsedIntent(None)
