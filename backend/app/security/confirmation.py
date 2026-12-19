"""Deterministic explicit-confirmation classifier (docs/03_LLD_CONTROL_PLANE.md §6).

Supports English, Romanized Hindi/Hinglish, and Devanagari Hindi.
Automatic veto tokens ALWAYS reject even when mixed with an affirmative word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

AFFIRMATIVE_PHRASES: tuple[str, ...] = (
    # English
    "yes confirm",
    "please proceed",
    "go ahead",
    "do it",
    "yes block it",
    "yes disable it",
    "yes enable it",
    "yes turn it off",
    "yes turn it on",
    "confirmed",
    "confirm",
    "yeah",
    "yep",
    "yes",
    # Romanized Hindi / Hinglish
    "theek hai kar do",
    "ji haan",
    "kar dijiye",
    "kar do",
    "band kar dijiye",
    "band kar do",
    "block kar dijiye",
    "block kar do",
    "chalu kar dijiye",
    "chalu kar do",
    "confirm hai",
    "haanji",
    "haan ji",
    "bilkul",
    "haan",
    "han",
    "ji",
    # Devanagari Hindi
    "जी हाँ",
    "जी हां",
    "कर दीजिए",
    "कर दो",
    "बंद कर दीजिए",
    "बंद कर दो",
    "ब्लॉक कर दीजिए",
    "ब्लॉक कर दो",
    "चालू कर दीजिए",
    "चालू कर दो",
    "बिल्कुल",
    "हाँ",
    "हां",
)

VETO_PHRASES: tuple[str, ...] = (
    # English
    "hold on",
    "not sure",
    "instead",
    "probably",
    "cancel",
    "change",
    "maybe",
    "later",
    "wait",
    "stop",
    "not",
    "no",
    # Contractions / negations (apostrophes are removed during normalisation: "don't" -> "dont")
    "dont",
    "doesnt",
    "didnt",
    "wont",
    "wouldnt",
    "cant",
    "cannot",
    "isnt",
    "arent",
    "never",
    "neither",
    "nor",
    "without",
    "decline",
    "refuse",
    "reject",
    "abort",
    "wrong",
    "incorrect",
    "mistake",
    "dont do",
    # Romanized Hindi / Hinglish
    "baad mein",
    "baad me",
    "nahin",
    "nahi",
    "shayad",
    "ruko",
    "rukho",
    "mat",
    "rehne do",
    "na na",
    "galat",
    "bilkul nahi",
    "mana",
    # Devanagari Hindi
    "बाद में",
    "नहीं",
    "नही",
    "शायद",
    "रुको",
    "मत",
    "ना ना",
    "गलत",
    "मना",
)

_PUNCT_RE = re.compile(r"[^\w\sऀ-ॿ]+", re.UNICODE)


@dataclass(frozen=True)
class ConfirmationResult:
    confirmed: bool
    reason: str
    matched_affirmative: str | None = None
    matched_veto: str | None = None


_APOSTROPHES = ("'", "\u2019", "\u2018", "\u02bc", "`", "\u00b4")


def _normalize(utterance: str) -> str:
    text = (utterance or "").strip().lower()
    # Remove apostrophes BEFORE punctuation stripping so "don't" -> "dont" (not "don t"),
    # which the veto list can match. Without this, "don't do it" matched the affirmative "do it".
    for ch in _APOSTROPHES:
        text = text.replace(ch, "")
    cleaned = _PUNCT_RE.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _compile_phrase_re(phrases: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(phrases, key=len, reverse=True)
    alt = "|".join(re.escape(p) for p in ordered)
    return re.compile(rf"(?<!\S)(?:{alt})(?!\S)", flags=re.UNICODE)


_VETO_RE = _compile_phrase_re(VETO_PHRASES)
_AFFIRMATIVE_RE = _compile_phrase_re(AFFIRMATIVE_PHRASES)


def evaluate_confirmation(utterance: str) -> ConfirmationResult:
    """Return confirmed=True ONLY for unambiguous affirmative caller utterances (single-pass O(N))."""
    norm = _normalize(utterance)
    if not norm:
        return ConfirmationResult(confirmed=False, reason="EMPTY_UTTERANCE")

    veto_m = _VETO_RE.search(norm)
    if veto_m is not None:
        return ConfirmationResult(
            confirmed=False,
            reason="VETO_TOKEN_DETECTED",
            matched_veto=veto_m.group(0),
        )

    aff_m = _AFFIRMATIVE_RE.search(norm)
    if aff_m is not None:
        return ConfirmationResult(
            confirmed=True,
            reason="EXPLICIT_AFFIRMATIVE",
            matched_affirmative=aff_m.group(0),
        )

    return ConfirmationResult(confirmed=False, reason="NO_AFFIRMATIVE_MATCH")
