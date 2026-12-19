"""Voice Activity Detection & barge-in controller (HLD §3.2).

Uses a 320 ms (10-frame) pre-roll ring buffer so the first syllable of an interruption
is never clipped, requires `barge_in_frames` (default 6 = 192 ms) sustained speech to
trigger barge-in (rejecting coughs/clicks), and flushes the utterance after `silence_frames`
(default 7 = 224 ms) of trailing silence.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from app.voice.audio import pcm_rms_norm


@dataclass(frozen=True)
class VADDecision:
    speaking: bool
    probability: float
    barge_in: bool = False
    utterance_pcm: bytes | None = None


def _default_energy_scorer(frame: bytes) -> float:
    """Zero-dependency normalized RMS scorer mapping typical speech to [0.65, 1.0]."""
    rms = pcm_rms_norm(frame)
    return min(1.0, round(rms * 10.0, 4))


class VoiceActivityDetector:
    def __init__(
        self,
        *,
        threshold: float = 0.65,
        barge_in_frames: int = 6,
        pre_roll_frames: int = 10,
        silence_frames: int = 7,
        max_utterance_frames: int = 470,  # ~15 seconds max per single turn
        scorer: Callable[[bytes], float] | None = None,
    ) -> None:
        self.threshold = threshold
        self.barge_in_frames = max(1, barge_in_frames)
        self.pre_roll_frames = max(0, pre_roll_frames)
        self.silence_frames = max(1, silence_frames)
        self.max_utterance_frames = max(10, max_utterance_frames)
        self._scorer = scorer or _default_energy_scorer

        self._pre_roll: deque[bytes] = deque(maxlen=self.pre_roll_frames)
        self._utterance: list[bytes] = []
        self._in_speech = False
        self._speech_streak = 0
        self._silence_streak = 0

    def reset(self) -> None:
        self._pre_roll.clear()
        self._utterance.clear()
        self._in_speech = False
        self._speech_streak = 0
        self._silence_streak = 0

    def process_frame(self, frame: bytes, *, assistant_speaking: bool = False) -> VADDecision:
        prob = float(self._scorer(frame))
        is_speech = prob >= self.threshold

        if is_speech:
            self._speech_streak += 1
            self._silence_streak = 0

            if assistant_speaking:
                self._pre_roll.append(frame)
                if self._speech_streak >= self.barge_in_frames:
                    # Start utterance capturing buffered pre-roll (first syllable intact)
                    self._in_speech = True
                    self._utterance = list(self._pre_roll)
                    self._pre_roll.clear()
                    return VADDecision(speaking=True, probability=prob, barge_in=True)
                return VADDecision(speaking=False, probability=prob, barge_in=False)

            if not self._in_speech:
                self._in_speech = True
                self._utterance = list(self._pre_roll)
                self._pre_roll.clear()
            self._utterance.append(frame)

            if len(self._utterance) >= self.max_utterance_frames:
                pcm = b"".join(self._utterance)
                self.reset()
                return VADDecision(speaking=False, probability=prob, utterance_pcm=pcm)

            return VADDecision(speaking=True, probability=prob)

        # Non-speech frame
        self._speech_streak = 0
        if not self._in_speech:
            self._pre_roll.append(frame)
            return VADDecision(speaking=False, probability=prob)

        self._utterance.append(frame)
        self._silence_streak += 1
        if self._silence_streak >= self.silence_frames:
            pcm = b"".join(self._utterance)
            self.reset()
            return VADDecision(speaking=False, probability=prob, utterance_pcm=pcm)

        return VADDecision(speaking=True, probability=prob)
