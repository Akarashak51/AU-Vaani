"""Real-time full-duplex 16 kHz PCM voice gateway, VAD barge-in & clause chunker."""
from app.voice.audio import (
    CHANNELS,
    FRAME_BYTES,
    FRAME_MS,
    FRAME_SAMPLES,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    TTS_CHUNK_BYTES,
    load_wav_as_pcm16k,
    pcm_duration_sec,
    pcm_rms_norm,
    slice_pcm_frames,
)
from app.voice.chunker import ClauseChunker
from app.voice.session_handler import VoiceSessionHandler
from app.voice.vad import VADDecision, VoiceActivityDetector

__all__ = [
    "CHANNELS",
    "ClauseChunker",
    "FRAME_BYTES",
    "FRAME_MS",
    "FRAME_SAMPLES",
    "SAMPLE_RATE",
    "SAMPLE_WIDTH",
    "TTS_CHUNK_BYTES",
    "VADDecision",
    "VoiceActivityDetector",
    "VoiceSessionHandler",
    "load_wav_as_pcm16k",
    "pcm_duration_sec",
    "pcm_rms_norm",
    "slice_pcm_frames",
]
