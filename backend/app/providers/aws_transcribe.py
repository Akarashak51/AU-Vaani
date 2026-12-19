"""Amazon Transcribe Streaming adapter (ap-south-1, en-IN / hi-IN multi-language ID)."""
from __future__ import annotations

import asyncio
from typing import Any

from app.providers.base import TranscriptEvent
from app.providers.circuit_breaker import CircuitBreaker


class AWSTranscribeStreamingSTT:
    """Streams 16 kHz mono int16 PCM to Amazon Transcribe Streaming inside `aws_region`."""

    def __init__(self, *, region: str = "ap-south-1", timeout_sec: float = 8.0) -> None:
        self.region = region
        self.timeout_sec = timeout_sec
        self.breaker = CircuitBreaker("aws_transcribe")

    async def _run_stream(self, pcm_bytes: bytes, language_hint: str) -> TranscriptEvent:
        try:
            from amazon_transcribe.client import TranscribeStreamingClient
            from amazon_transcribe.handlers import TranscriptResultStreamHandler
            from amazon_transcribe.model import TranscriptEvent as AWSTranscriptEvent
        except ImportError as exc:
            raise RuntimeError(
                "Optional dependency 'amazon-transcribe' is not installed. "
                "Install with: pip install '/app/backend[voice]'"
            ) from exc

        finals: list[str] = []
        confidences: list[float] = []
        detected_lang = "en-IN" if language_hint == "en-IN" else "hi-IN"

        class _Collector(TranscriptResultStreamHandler):
            async def handle_transcript_event(self, transcript_event: AWSTranscriptEvent) -> None:
                nonlocal detected_lang
                for res in transcript_event.transcript.results:
                    if res.is_partial or not res.alternatives:
                        continue
                    alt = res.alternatives[0]
                    if alt.transcript:
                        finals.append(alt.transcript.strip())
                    if getattr(res, "language_code", None):
                        detected_lang = str(res.language_code)
                    for item in getattr(alt, "items", []) or []:
                        conf = getattr(item, "confidence", None)
                        if conf is not None:
                            confidences.append(float(conf))

        client = TranscribeStreamingClient(region=self.region)
        kwargs: dict[str, Any] = {
            "media_sample_rate_hz": 16000,
            "media_encoding": "pcm",
        }
        if language_hint in {"en-IN", "hi-IN"}:
            kwargs["language_code"] = language_hint
        else:
            kwargs["identify_multiple_languages"] = True
            kwargs["language_options"] = ["hi-IN", "en-IN"]
            kwargs["preferred_language"] = "hi-IN"

        stream = await client.start_stream_transcription(**kwargs)
        chunk_size = 4096

        async def _write_chunks() -> None:
            for offset in range(0, len(pcm_bytes), chunk_size):
                await stream.input_stream.send_audio_event(audio_chunk=pcm_bytes[offset : offset + chunk_size])
            await stream.input_stream.end_stream()

        handler = _Collector(stream.output_stream)
        await asyncio.wait_for(asyncio.gather(_write_chunks(), handler.handle_events()), timeout=self.timeout_sec)

        text = " ".join(finals).strip()
        avg_conf = round(sum(confidences) / len(confidences), 3) if confidences else (0.90 if text else 0.0)
        return TranscriptEvent(text=text, is_final=True, detected_language=detected_lang, confidence=avg_conf)

    async def transcribe_pcm(self, pcm_bytes: bytes, *, language_hint: str = "auto") -> TranscriptEvent:
        if not pcm_bytes:
            return TranscriptEvent(text="", is_final=True, confidence=0.0)
        return await self.breaker.call(lambda: self._run_stream(pcm_bytes, language_hint))
