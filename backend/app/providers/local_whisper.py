"""Free, offline speech-to-text for local dev (no AWS): faster-whisper running on CPU.

Enable with LOCAL_STT=whisper in .env and `pip install faster-whisper`. The model (~460 MB for
"small") is downloaded once on first use. Falls back to the canned mock transcript on any failure,
so the demo never crashes.
"""
from __future__ import annotations

import asyncio
import logging

from app.providers.base import TranscriptEvent
from app.providers.mock import MockSTTProvider

log = logging.getLogger(__name__)
_MODEL = None


def _get_model(size: str):
    global _MODEL  # noqa: PLW0603
    if _MODEL is None:
        from faster_whisper import WhisperModel  # lazy: optional dependency

        _MODEL = WhisperModel(size, device="cpu", compute_type="int8")
    return _MODEL


class LocalWhisperSTTProvider:
    def __init__(self, model_size: str = "small") -> None:
        self.model_size = model_size

    def _run(self, pcm_bytes: bytes, language_hint: str) -> tuple[str, str, float]:
        import numpy as np

        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype("float32") / 32768.0
        lang = {"hi-IN": "hi", "en-IN": "en", "hi": "hi", "en": "en"}.get(language_hint)
        segments, info = _get_model(self.model_size).transcribe(
            audio, language=lang, beam_size=1, vad_filter=True
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, info.language, float(info.language_probability)

    async def transcribe_pcm(self, pcm_bytes: bytes, *, language_hint: str = "auto") -> TranscriptEvent:
        if not pcm_bytes:
            return TranscriptEvent(text="", is_final=True, confidence=0.0)
        try:
            text, lang, prob = await asyncio.to_thread(self._run, pcm_bytes, language_hint)
            if text:
                return TranscriptEvent(
                    text=text,
                    is_final=True,
                    detected_language="hi-IN" if lang == "hi" else "en-IN",
                    confidence=round(max(0.5, min(prob, 0.99)), 2),
                )
        except Exception:  # noqa: BLE001 - optional dependency / model download may be unavailable
            log.exception("Local Whisper STT unavailable; using canned mock transcript")
        return await MockSTTProvider().transcribe_pcm(pcm_bytes, language_hint=language_hint)
