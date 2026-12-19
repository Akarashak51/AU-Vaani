"""16 kHz mono int16 PCM audio framing & stdlib WAV loader (Python 3.10–3.13+ safe)."""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2          # 16-bit signed little-endian PCM
CHANNELS = 1              # mono
FRAME_SAMPLES = 512       # Silero VAD v5 native window at 16 kHz
FRAME_MS = 32.0           # 512 / 16000 * 1000
FRAME_BYTES = FRAME_SAMPLES * SAMPLE_WIDTH  # 1,024 bytes
TTS_CHUNK_BYTES = 4096


def pcm_duration_sec(pcm_bytes: bytes) -> float:
    return round(len(pcm_bytes) / float(SAMPLE_RATE * SAMPLE_WIDTH), 3)


def pcm_rms_norm(frame: bytes) -> float:
    """Return normalized RMS energy in [0.0, 1.0] for a 16-bit signed LE PCM frame."""
    n_samples = len(frame) // 2
    if n_samples == 0:
        return 0.0
    samples = struct.unpack(f"<{n_samples}h", frame[: n_samples * 2])
    mean_sq = sum(s * s for s in samples) / n_samples
    return min(1.0, math.sqrt(mean_sq) / 32768.0)


def slice_pcm_frames(pcm_bytes: bytes, *, pad_last: bool = True) -> list[bytes]:
    """Slice raw PCM bytes into exact 1,024-byte (32.0 ms) frames."""
    if not pcm_bytes:
        return []
    frames: list[bytes] = []
    for offset in range(0, len(pcm_bytes), FRAME_BYTES):
        chunk = pcm_bytes[offset : offset + FRAME_BYTES]
        if len(chunk) < FRAME_BYTES:
            if pad_last:
                chunk = chunk + (b"\x00" * (FRAME_BYTES - len(chunk)))
            else:
                break
        frames.append(chunk)
    return frames


def _stereo_to_mono(samples: tuple[int, ...], n_channels: int) -> list[int]:
    if n_channels == 1:
        return list(samples)
    out: list[int] = []
    for i in range(0, len(samples), n_channels):
        group = samples[i : i + n_channels]
        out.append(int(sum(group) / len(group)))
    return out


def _linear_resample(samples: list[int], src_rate: int, dst_rate: int) -> list[int]:
    if src_rate == dst_rate or not samples:
        return samples
    ratio = src_rate / float(dst_rate)
    out_len = max(1, int(round(len(samples) / ratio)))
    last_idx = len(samples) - 1
    out: list[int] = []
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        s0 = samples[min(idx, last_idx)]
        s1 = samples[min(idx + 1, last_idx)]
        val = int(round(s0 + (s1 - s0) * frac))
        out.append(max(-32768, min(32767, val)))
    return out


def load_wav_as_pcm16k(path: Path) -> bytes:
    """Read a 16-bit PCM WAV file and return 16 kHz mono int16 little-endian bytes."""
    with wave.open(str(path), "rb") as wf:
        sampwidth = wf.getsampwidth()
        if sampwidth != 2:
            raise ValueError(f"Unsupported WAV sample width {sampwidth} bytes (expected 2-byte 16-bit PCM).")
        n_channels = wf.getnchannels()
        src_rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    n_total = len(raw) // 2
    if n_total == 0:
        return b""
    samples = struct.unpack(f"<{n_total}h", raw)
    mono = _stereo_to_mono(samples, n_channels)
    resampled = _linear_resample(mono, src_rate, SAMPLE_RATE)
    return struct.pack(f"<{len(resampled)}h", *resampled)


def load_audio_as_pcm16k(path: Path) -> bytes:
    """Decode WAV (stdlib) or compressed audio (.m4a, .mp3, .ogg, .flac via ffmpeg) to 16 kHz mono int16 PCM."""
    if path.suffix.lower() == ".wav":
        return load_wav_as_pcm16k(path)

    import shutil
    import subprocess

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError(
            f"Cannot decode '{path.name}': 'ffmpeg' is not installed. "
            f"Install ffmpeg or convert with: ffmpeg -i \"{path.name}\" -ar 16000 -ac 1 \"{path.stem}.wav\""
        )
    proc = subprocess.run(
        [
            ffmpeg_bin, "-v", "error", "-i", str(path),
            "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(SAMPLE_RATE),
            "pipe:1",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg failed decoding '{path.name}': {err}")
    return proc.stdout
