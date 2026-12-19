"""Async provider interfaces for STT, LLM, and TTS (ADR-001)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class TranscriptEvent:
    text: str
    is_final: bool = True
    detected_language: str = "hinglish"
    confidence: float = 0.95


@dataclass(frozen=True)
class TTSChunk:
    pcm_bytes: bytes
    sample_rate: int = 16000
    is_last: bool = False


@runtime_checkable
class STTProvider(Protocol):
    async def transcribe_pcm(self, pcm_bytes: bytes, *, language_hint: str = "auto") -> TranscriptEvent:
        """Transcribe a complete 16 kHz mono int16 PCM utterance."""
        ...


@runtime_checkable
class LLMProvider(Protocol):
    async def stream_reply(
        self,
        *,
        system_prompt: str,
        user_text: str,
        max_tokens: int = 180,
    ) -> AsyncIterator[str]:
        """Yield incremental text tokens for concise voice rendering."""
        ...


@runtime_checkable
class TTSProvider(Protocol):
    async def stream_synthesize(
        self,
        text: str,
        *,
        language: str = "hinglish",
    ) -> AsyncIterator[TTSChunk]:
        """Yield streaming 16 kHz mono int16 PCM audio chunks for `text`."""
        ...
