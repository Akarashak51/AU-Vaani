"""Deterministic zero-cost mock speech/LLM adapters for offline tests & local dev without AWS creds."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from app.providers.base import TranscriptEvent, TTSChunk


class MockSTTProvider:
    def __init__(self, canned_text: str = "Zero-balance account kaunsa hai?", confidence: float = 0.96) -> None:
        self.canned_text = canned_text
        self.confidence = confidence

    async def transcribe_pcm(self, pcm_bytes: bytes, *, language_hint: str = "auto") -> TranscriptEvent:
        if not pcm_bytes:
            return TranscriptEvent(text="", is_final=True, confidence=0.0)
        return TranscriptEvent(
            text=self.canned_text,
            is_final=True,
            detected_language="hinglish" if language_hint == "auto" else language_hint,
            confidence=self.confidence,
        )


class MockLLMProvider:
    async def stream_reply(
        self,
        *,
        system_prompt: str,
        user_text: str,
        max_tokens: int = 180,
    ) -> AsyncIterator[str]:
        for word in (user_text or "").split():
            yield word + " "


class MockTTSProvider:
    """Emits silent 16 kHz int16 PCM frames proportional to text length."""

    def __init__(self, chunk_delay_sec: float = 0.0) -> None:
        self.chunk_delay_sec = chunk_delay_sec

    async def stream_synthesize(
        self,
        text: str,
        *,
        language: str = "hinglish",
    ) -> AsyncIterator[TTSChunk]:
        n_chunks = max(1, min(8, len((text or "").strip()) // 24 + 1))
        for i in range(n_chunks):
            if self.chunk_delay_sec > 0:
                await asyncio.sleep(self.chunk_delay_sec)
            yield TTSChunk(pcm_bytes=b"\x00" * 1024, sample_rate=16000, is_last=(i == n_chunks - 1))
