"""Factory constructing the strictly AWS-native voice provider tuple (or mock for offline tests)."""
from __future__ import annotations

from typing import Any

from app.providers.aws_bedrock import AWSBedrockLLM
from app.providers.aws_polly import AWSPollyNeuralTTS
from app.providers.aws_transcribe import AWSTranscribeStreamingSTT
from app.providers.base import LLMProvider, STTProvider, TTSProvider
from app.providers.mock import MockLLMProvider, MockSTTProvider, MockTTSProvider


def build_voice_providers(
    settings: Any,
    *,
    use_mock: bool = False,
) -> tuple[STTProvider, LLMProvider, TTSProvider]:
    if use_mock:
        if getattr(settings, "local_stt", "off") == "whisper":
            from app.providers.local_whisper import LocalWhisperSTTProvider

            return (
                LocalWhisperSTTProvider(getattr(settings, "local_whisper_model", "small")),
                MockLLMProvider(),
                MockTTSProvider(),
            )
        return MockSTTProvider(), MockLLMProvider(), MockTTSProvider()
    stt = AWSTranscribeStreamingSTT(region=settings.aws_region)
    llm = AWSBedrockLLM(
        region=settings.aws_region,
        model_id=settings.bedrock_model_id,
        guardrail_id=settings.bedrock_guardrail_id,
    )
    tts = AWSPollyNeuralTTS(region=settings.aws_region, voice_id=settings.polly_voice_id)
    return stt, llm, tts
