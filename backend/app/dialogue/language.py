"""Lightweight deterministic EN / HI (Devanagari) / Hinglish detector (FR-01, FR-10)."""
from __future__ import annotations

import re
from typing import Literal

LangCode = Literal["en-IN", "hi-IN", "hinglish"]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[a-z]+")

_HINGLISH_CUES = frozenset({
    "mera", "meri", "mere", "aap", "aapka", "aapki", "aapke", "mujhe", "humara",
    "karo", "karna", "kijiye", "batao", "bataiye", "bataye", "dekho", "dikhao",
    "kitna", "kitni", "kitne", "kya", "kaun", "kaunsa", "kaunsi", "kab", "kahan",
    "hai", "hain", "tha", "thi", "hoga", "milega", "milegi", "milenge",
    "nahi", "nahin", "mat", "haan", "han", "haanji", "ji", "bilkul", "theek",
    "band", "chalu", "sirf", "wala", "wali", "wale", "pe", "par", "mein",
    "usme", "uski", "uska", "iske", "pichle", "abhi", "baat", "karao", "chahiye",
    "aur", "ya", "toh", "bhi", "koi", "kuch", "ruko", "shayad", "baad", "kripya",
    "namaste", "dhanyawad", "shukriya",
})


def detect_language(text: str, previous: str = "hinglish") -> LangCode:
    """Classify caller utterance as `hi-IN`, `hinglish`, or `en-IN`."""
    raw = (text or "").strip()
    if not raw:
        return previous if previous in ("en-IN", "hi-IN", "hinglish") else "en-IN"

    if _DEVANAGARI_RE.search(raw):
        return "hi-IN"

    words = _LATIN_WORD_RE.findall(raw.lower())
    if not words:
        # Digit-only turns (mobile number, OTP, last-4) carry no language signal: keep the caller's language,
        # and default to English (not Hinglish) when the session has no language yet ("auto").
        return previous if previous in ("en-IN", "hi-IN", "hinglish") else "en-IN"

    cue_hits = sum(1 for w in words if w in _HINGLISH_CUES)
    if cue_hits >= 1:
        return "hinglish"
    return "en-IN"
