"""Per-turn voice latency telemetry & CloudWatch Embedded Metric Format (EMF).

Tracks stage durations using `time.perf_counter_ns()` per docs/02_HLD_ARCHITECTURE.md §5
and emits structured EMF JSON under namespace `AUVaani/Voice` (docs/10_RUNBOOK_DEPLOYMENT.md §5).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("au_vaani.telemetry")

# Indicative AWS ap-south-1 gross rates converted at 84 INR/USD for per-turn cost awareness
USD_TO_INR = 84.0
TRANSCRIBE_USD_PER_SEC = 0.024 / 60.0       # ~$0.024/min streaming
POLLY_NEURAL_USD_PER_CHAR = 16.0 / 1_000_000.0  # $16 per 1M chars
BEDROCK_USD_PER_IN_TOKEN = 1.00 / 1_000_000.0   # Claude Haiku 4.5 Bedrock (in. profile)
BEDROCK_USD_PER_OUT_TOKEN = 5.00 / 1_000_000.0


def estimate_aws_turn_cost_inr(
    *,
    audio_seconds: float = 0.0,
    tts_chars: int = 0,
    llm_input_tokens: int = 0,
    llm_output_tokens: int = 0,
) -> float:
    usd = (
        max(0.0, audio_seconds) * TRANSCRIBE_USD_PER_SEC
        + max(0, tts_chars) * POLLY_NEURAL_USD_PER_CHAR
        + max(0, llm_input_tokens) * BEDROCK_USD_PER_IN_TOKEN
        + max(0, llm_output_tokens) * BEDROCK_USD_PER_OUT_TOKEN
    )
    return round(usd * USD_TO_INR, 4)


@dataclass
class TurnLatencyTracker:
    interaction_id: str
    turn_id: int
    provider_stack: str = "aws"
    _t0_ns: int = field(default_factory=time.perf_counter_ns)
    _marks_ns: dict[str, int] = field(default_factory=dict)
    vad_end_ms: float = 0.0
    stt_final_ms: float = 0.0
    llm_ttft_ms: float = 0.0
    tool_exec_ms: float = 0.0
    tts_ttfb_ms: float = 0.0
    e2e_ttfa_ms: float = 0.0
    audio_seconds: float = 0.0
    tts_chars: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0

    def start_stage(self, name: str) -> None:
        self._marks_ns[name] = time.perf_counter_ns()

    def end_stage(self, name: str) -> float:
        start = self._marks_ns.get(name, self._t0_ns)
        elapsed_ms = round((time.perf_counter_ns() - start) / 1_000_000.0, 2)
        if hasattr(self, f"{name}_ms"):
            setattr(self, f"{name}_ms", elapsed_ms)
        return elapsed_ms

    def mark_first_audio(self) -> float:
        if self.e2e_ttfa_ms == 0.0:
            self.e2e_ttfa_ms = round((time.perf_counter_ns() - self._t0_ns) / 1_000_000.0, 2)
        return self.e2e_ttfa_ms

    @property
    def est_cost_inr(self) -> float:
        return estimate_aws_turn_cost_inr(
            audio_seconds=self.audio_seconds,
            tts_chars=self.tts_chars,
            llm_input_tokens=self.llm_input_tokens,
            llm_output_tokens=self.llm_output_tokens,
        )

    def to_ws_event(self) -> dict[str, Any]:
        """Payload matching `metrics.turn` in docs/04_API_AND_WS_CONTRACT.md §3.3."""
        return {
            "type": "metrics.turn",
            "turn_id": self.turn_id,
            "vad_end_ms": self.vad_end_ms,
            "stt_final_ms": self.stt_final_ms,
            "llm_ttft_ms": self.llm_ttft_ms,
            "tool_exec_ms": self.tool_exec_ms,
            "tts_ttfb_ms": self.tts_ttfb_ms,
            "e2e_ttfa_ms": self.e2e_ttfa_ms,
            "est_cost_inr": self.est_cost_inr,
        }

    def to_cloudwatch_emf(self) -> dict[str, Any]:
        """CloudWatch Embedded Metric Format log envelope (namespace `AUVaani/Voice`)."""
        return {
            "_aws": {
                "Timestamp": int(time.time() * 1000),
                "CloudWatchMetrics": [
                    {
                        "Namespace": "AUVaani/Voice",
                        "Dimensions": [["ProviderStack"]],
                        "Metrics": [
                            {"Name": "E2E_TTFA_ms", "Unit": "Milliseconds"},
                            {"Name": "ToolExecLatency_ms", "Unit": "Milliseconds"},
                            {"Name": "STTFinalLatency_ms", "Unit": "Milliseconds"},
                            {"Name": "TTSTTFBLatency_ms", "Unit": "Milliseconds"},
                        ],
                    }
                ],
            },
            "ProviderStack": self.provider_stack,
            "interaction_id": self.interaction_id,
            "turn_id": self.turn_id,
            "E2E_TTFA_ms": self.e2e_ttfa_ms,
            "ToolExecLatency_ms": self.tool_exec_ms,
            "STTFinalLatency_ms": self.stt_final_ms,
            "TTSTTFBLatency_ms": self.tts_ttfb_ms,
            "est_cost_inr": self.est_cost_inr,
        }

    def emit(self) -> dict[str, Any]:
        emf = self.to_cloudwatch_emf()
        logger.info("turn_metrics", extra={"emf": emf})
        return emf
