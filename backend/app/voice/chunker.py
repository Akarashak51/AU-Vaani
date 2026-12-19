"""Punctuation-aware clause chunker for low-latency streaming TTS (HLD §5).

Flushes on the earliest qualifying break: sentence boundaries (`।`, `.`, `?`, `!`, newline)
or `,` / `;` once at least `min_comma_words` (default 8) words have buffered.
"""
from __future__ import annotations

import re

_HARD_BREAK_RE = re.compile(r"([।.?!\n]+)")
_SOFT_BREAK_RE = re.compile(r"([,;]+)")


class ClauseChunker:
    def __init__(self, *, min_comma_words: int = 8) -> None:
        self.min_comma_words = max(2, min_comma_words)
        self._buf = ""

    def push(self, token: str) -> list[str]:
        if not token:
            return []
        self._buf += token
        emitted: list[str] = []

        while True:
            hm = _HARD_BREAK_RE.search(self._buf)
            hard_end = hm.end() if hm else None

            soft_end = None
            for sm in _SOFT_BREAK_RE.finditer(self._buf):
                if hard_end is not None and sm.end() > hard_end:
                    break
                candidate = self._buf[: sm.end()].strip()
                if len(candidate.split()) >= self.min_comma_words:
                    soft_end = sm.end()
                    break

            cut_points = [p for p in (hard_end, soft_end) if p is not None]
            if not cut_points:
                break
            cut = min(cut_points)
            piece = self._buf[:cut].strip()
            self._buf = self._buf[cut:].lstrip()
            if piece:
                emitted.append(piece)

        return emitted

    def flush(self) -> list[str]:
        rem = self._buf.strip()
        self._buf = ""
        return [rem] if rem else []

    @classmethod
    def split_text(cls, text: str, *, min_comma_words: int = 8) -> list[str]:
        c = cls(min_comma_words=min_comma_words)
        out = c.push(text)
        out.extend(c.flush())
        return out
