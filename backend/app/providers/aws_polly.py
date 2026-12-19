"""Amazon Polly Neural TTS adapter (Kajal — non-imitative bilingual EN-IN / HI-IN in Mumbai)."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator
from typing import Any

from app.providers.base import TTSChunk
from app.providers.circuit_breaker import CircuitBreaker

TTS_CHUNK_BYTES = 4096
MAX_CACHE_ENTRIES = 32


class AWSPollyNeuralTTS:
    """Synthesizes 16 kHz mono int16 PCM speech via Amazon Polly Neural with static LRU cache."""

    def __init__(
        self,
        *,
        region: str = "ap-south-1",
        voice_id: str = "Kajal",
        engine: str = "neural",
    ) -> None:
        self.region = region
        self.voice_id = voice_id
        self.engine = engine
        self.breaker = CircuitBreaker("aws_polly")
        self._client: Any = None
        self._cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3

            self._client = boto3.client("polly", region_name=self.region)
        return self._client

    def _synthesize_sync(self, text: str, language_code: str) -> bytes:
        resp = self._get_client().synthesize_speech(
            Engine=self.engine,
            VoiceId=self.voice_id,
            LanguageCode=language_code,
            OutputFormat="pcm",
            SampleRate="16000",
            Text=text,
        )
        stream = resp["AudioStream"]
        try:
            return bytes(stream.read())
        finally:
            stream.close()

    async def stream_synthesize(
        self,
        text: str,
        *,
        language: str = "hinglish",
    ) -> AsyncIterator[TTSChunk]:
        clean = (text or "").strip()
        if not clean:
            return
        lang_code = "hi-IN" if language in {"hi-IN", "hinglish"} else "en-IN"
        cache_key = (lang_code, clean)

        pcm = self._cache.get(cache_key)
        if pcm is None:
            pcm = await self.breaker.call(lambda: asyncio.to_thread(self._synthesize_sync, clean, lang_code))
            if len(clean) <= 220:
                self._cache[cache_key] = pcm
                if len(self._cache) > MAX_CACHE_ENTRIES:
                    self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(cache_key)

        total = len(pcm)
        for offset in range(0, total, TTS_CHUNK_BYTES):
            end = min(total, offset + TTS_CHUNK_BYTES)
            yield TTSChunk(pcm_bytes=pcm[offset:end], sample_rate=16000, is_last=(end >= total))
