"""Three-point PII redaction and last-4 masking middleware (docs/03_LLD_CONTROL_PLANE.md §7).

Applied symmetrically at:
1. mock_bank -> LLM serializer
2. LLM -> TTS output gate
3. application -> CloudWatch / PostgreSQL audit logger
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Context-aware credential patterns (PIN, CVV, OTP, password, MPIN, TPIN)
_OTP_CONTEXT_RE = re.compile(
    r"(?i)\b(otp|one[\s-]?time[\s-]?password)\b([^0-9\n]{0,16}?)(\d{4,8})\b"
)
_CRED_CONTEXT_RE = re.compile(
    r"(?i)\b(pin|atm[\s-]?pin|mpin|tpin|cvv|cvc|password|passcode)\b([^0-9\n]{0,16}?)(\d{3,8})\b"
)
_CIF_RE = re.compile(r"\b(CIF)[\s-]?([A-Z0-9]{4,12})\b", re.IGNORECASE)
_CARD_SEP_RE = re.compile(r"(?<!\d)(?:\d{4}[\s-]){3}\d{4}(?!\d)")
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?([6-9]\d{9})(?!\d)")
_ACCOUNT_LONG_RE = re.compile(r"(?<!\d)(\d{11,18})(?!\d)")

# Protected patterns (ISO dates/timestamps, reference IDs) to avoid false positives
_PROTECTED_RE = re.compile(
    r"(?:AUV-(?:TXN|20\d{6})-[A-Z0-9]+|\b20\d{2}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)?\b|(?i:(?:₹|rs\.?|inr)\s*[\d,]+(?:\.\d{1,2})?))"
)

SENSITIVE_KEYS_DROP = frozenset({
    "otp", "otp_plain", "pin", "cvv", "cvc", "password", "mpin", "tpin",
    "account_number", "account_number_raw", "card_number", "card_number_raw",
    "mobile", "mobile_normalized", "mobile_e164", "mobile_raw",
})


@dataclass
class RedactionResult:
    text: str
    hits: list[str] = field(default_factory=list)
    credential_detected: bool = False
    otp_detected: bool = False


def mask_account(acct: str | None) -> str:
    digits = re.sub(r"\D", "", str(acct or ""))
    if not digits:
        return "XXXX"
    return f"XXXX{digits[-4:].zfill(4)}"


def mask_card(card: str | None) -> str:
    digits = re.sub(r"\D", "", str(card or ""))
    if not digits:
        return "XXXX-XXXX-XXXX-XXXX"
    return f"XXXX-XXXX-XXXX-{digits[-4:].zfill(4)}"


def mask_mobile(mobile: str | None) -> str:
    digits = re.sub(r"\D", "", str(mobile or ""))
    if not digits:
        return "XXXXXX0000"
    return f"XXXXXX{digits[-4:].zfill(4)}"


def mask_cif(cif: str | None) -> str:
    raw = str(cif or "").strip()
    if len(raw) <= 3:
        return "CIF***"
    return f"CIF***{raw[-3:]}"


def mask_name_for_audit(full_name: str | None) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    if not parts:
        return "Unknown"
    if len(parts) == 1:
        return f"{parts[0][0].upper()}."
    return f"{parts[0][0].upper()}. {parts[-1]}"


def _luhn_valid(number_str: str) -> bool:
    digits = [int(ch) for ch in number_str if ch.isdigit()]
    if not (13 <= len(digits) <= 19):
        return False
    total = 0
    parity = len(digits) % 2
    for idx, d in enumerate(digits):
        if idx % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact_text(text: str, otp_pending: bool = False) -> RedactionResult:
    """Scrub PII and credentials from arbitrary text while preserving IDs, dates, and amounts."""
    if not text:
        return RedactionResult(text=text)

    hits: list[str] = []
    cred_detected = False
    otp_detected = False

    protected: dict[str, str] = {}

    def _stash(match: re.Match[str]) -> str:
        token = f"__AUV_PROT_{len(protected)}__"
        protected[token] = match.group(0)
        return token

    working = _PROTECTED_RE.sub(_stash, text)

    def _repl_otp(m: re.Match[str]) -> str:
        nonlocal otp_detected, cred_detected
        otp_detected = True
        cred_detected = True
        hits.append("OTP")
        return f"{m.group(1)}{m.group(2)}[REDACTED_OTP]"

    working = _OTP_CONTEXT_RE.sub(_repl_otp, working)

    if otp_pending:
        def _repl_bare_otp(m: re.Match[str]) -> str:
            nonlocal otp_detected, cred_detected
            otp_detected = True
            cred_detected = True
            hits.append("OTP_BARE")
            return "[REDACTED_OTP]"

        working = re.sub(r"(?<![₹Rs\d.,])\b\d{6}\b(?![\d.,])", _repl_bare_otp, working)

    def _repl_cred(m: re.Match[str]) -> str:
        nonlocal cred_detected
        cred_detected = True
        hits.append("CREDENTIAL")
        return f"{m.group(1)}{m.group(2)}[REDACTED_CREDENTIAL]"

    working = _CRED_CONTEXT_RE.sub(_repl_cred, working)

    def _repl_card_sep(m: re.Match[str]) -> str:
        hits.append("CARD")
        return mask_card(m.group(0))

    working = _CARD_SEP_RE.sub(_repl_card_sep, working)

    def _repl_cif(m: re.Match[str]) -> str:
        hits.append("CIF")
        return mask_cif(m.group(2))

    working = _CIF_RE.sub(_repl_cif, working)

    def _repl_long_digits(m: re.Match[str]) -> str:
        raw = m.group(1)
        if _luhn_valid(raw):
            hits.append("CARD")
            return mask_card(raw)
        hits.append("ACCOUNT")
        return mask_account(raw)

    working = _ACCOUNT_LONG_RE.sub(_repl_long_digits, working)

    def _repl_mobile(m: re.Match[str]) -> str:
        hits.append("MOBILE")
        return mask_mobile(m.group(1))

    working = _MOBILE_RE.sub(_repl_mobile, working)

    for token, orig in protected.items():
        working = working.replace(token, orig)

    return RedactionResult(
        text=working,
        hits=hits,
        credential_detected=cred_detected,
        otp_detected=otp_detected,
    )


def redact_dict(payload: Any, otp_pending: bool = False) -> Any:
    """Recursively mask sensitive keys and string values in dicts/lists."""
    if isinstance(payload, dict):
        cleaned: dict[str, Any] = {}
        for k, v in payload.items():
            kl = str(k).lower()
            if kl in SENSITIVE_KEYS_DROP:
                if "otp" in kl:
                    cleaned[k] = "[REDACTED_OTP]"
                elif any(x in kl for x in ("pin", "cvv", "cvc", "password")):
                    cleaned[k] = "[REDACTED_CREDENTIAL]"
                elif "mobile" in kl:
                    cleaned[k] = mask_mobile(str(v))
                elif "card" in kl:
                    cleaned[k] = mask_card(str(v))
                else:
                    cleaned[k] = mask_account(str(v))
            elif kl == "cif_id":
                cleaned[k] = mask_cif(str(v))
            else:
                cleaned[k] = redact_dict(v, otp_pending=otp_pending)
        return cleaned
    if isinstance(payload, list):
        return [redact_dict(item, otp_pending=otp_pending) for item in payload]
    if isinstance(payload, str):
        return redact_text(payload, otp_pending=otp_pending).text
    return payload
