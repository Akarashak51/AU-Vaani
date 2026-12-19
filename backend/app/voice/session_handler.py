"""Full-duplex WebSocket call session handler (`/ws/call/{session_id}`, API Contract §3)."""
from __future__ import annotations

import asyncio
import datetime as dt
import time
from typing import Any

from app.control_plane.fsm import RedisFSM
from app.dialogue.manager import DialogueManager, DialogueTurnResponse
from app.providers.base import STTProvider, TTSProvider
from app.security.redactor import redact_text
from app.telemetry.metrics import TurnLatencyTracker
from app.voice.audio import SAMPLE_RATE, pcm_duration_sec
from app.voice.chunker import ClauseChunker
from app.voice.vad import VoiceActivityDetector


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


class VoiceSessionHandler:
    """Coordinates binary 16 kHz PCM ingress, VAD barge-in, STT, DialogueManager, and streaming TTS."""

    def __init__(
        self,
        *,
        websocket: Any,
        session_id: str,
        interaction_id: str,
        fsm: RedisFSM,
        dialogue: DialogueManager,
        stt: STTProvider,
        tts: TTSProvider,
        vad: VoiceActivityDetector | None = None,
        max_call_duration_sec: int = 600,
    ) -> None:
        self.ws = websocket
        self.session_id = session_id
        self.interaction_id = interaction_id
        self.fsm = fsm
        self.dialogue = dialogue
        self.stt = stt
        self.tts = tts
        self.vad = vad or VoiceActivityDetector()
        self.max_call_duration_sec = max_call_duration_sec

        self.generation_id = 0
        self.active_turn_id = 0
        self.last_played_ms = 0
        self._tts_task: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        self._started_at = time.monotonic()
        self._flags_cache: dict[str, str] = {}
        self._flags_fetched_at: float = 0.0
        self._flags_ttl_sec: float = 2.0
        self.turn_intents: set[str] = set()
        self.turn_ttfa_ms: list[float] = []
        self.total_est_cost_inr: float = 0.0
        self.had_action: bool = False
        self.was_escalated: bool = False
        self.escalated_dept: str | None = None

    @property
    def assistant_speaking(self) -> bool:
        return self._tts_task is not None and not self._tts_task.done()

    async def send_json_safe(self, payload: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.ws.send_json(payload)

    async def send_bytes_safe(self, data: bytes) -> None:
        async with self._send_lock:
            await self.ws.send_bytes(data)

    async def emit_isolated_sms(self, payload: dict[str, Any]) -> None:
        """Isolated mock-SMS OTP side-channel (never enters LLM context or logs)."""
        await self.send_json_safe(payload)

    async def cancel_tts(self, *, emit_barge_in: bool = True) -> None:
        self.generation_id += 1
        task = self._tts_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tts_task = None
        if emit_barge_in:
            await self.send_json_safe({
                "type": "barge_in",
                "canceled_turn_id": self.active_turn_id,
                "new_generation_id": self.generation_id,
                "ts": _now_iso(),
            })

    async def _stream_tts(self, resp: DialogueTurnResponse, gen_id: int, tracker: TurnLatencyTracker) -> None:
        clauses = ClauseChunker.split_text(resp.reply_text)
        if not clauses:
            return
        tracker.tts_chars = len(resp.reply_text)
        await self.send_json_safe({
            "type": "tts.start",
            "turn_id": resp.turn_id,
            "generation_id": gen_id,
            "sample_rate": SAMPLE_RATE,
        })
        first_chunk = True
        tracker.start_stage("tts_ttfb")
        try:
            for clause in clauses:
                if gen_id != self.generation_id:
                    return
                async for chunk in self.tts.stream_synthesize(clause, language=resp.language):
                    if gen_id != self.generation_id:
                        return
                    if first_chunk:
                        tracker.end_stage("tts_ttfb")
                        tracker.mark_first_audio()
                        first_chunk = False
                    if chunk.pcm_bytes:
                        await self.send_bytes_safe(chunk.pcm_bytes)
        except Exception as exc:  # noqa: BLE001 - TTS outage must never crash the call
            await self.send_json_safe({
                "type": "tts.error",
                "turn_id": resp.turn_id,
                "message": f"TTS unavailable: {type(exc).__name__}",
            })
        finally:
            if gen_id == self.generation_id:
                await self.send_json_safe({
                    "type": "tts.end",
                    "turn_id": resp.turn_id,
                    "generation_id": gen_id,
                })
                if tracker.e2e_ttfa_ms > 0:
                    self.turn_ttfa_ms.append(tracker.e2e_ttfa_ms)
                self.total_est_cost_inr += tracker.est_cost_inr
                tracker.emit()
                await self.send_json_safe(tracker.to_ws_event())

    async def process_text_turn(
        self,
        text: str,
        *,
        confidence: float = 1.0,
        detected_language: str | None = None,
        tracker: TurnLatencyTracker | None = None,
        wait_for_tts: bool = False,
    ) -> DialogueTurnResponse:
        if self.assistant_speaking:
            await self.cancel_tts(emit_barge_in=True)

        prev_sess = await self.fsm.get_session(self.session_id)
        prev_state = prev_sess.get("state", "UNVERIFIED")
        tr = tracker or TurnLatencyTracker(self.interaction_id, int(prev_sess.get("current_turn", "0")) + 1)

        tr.start_stage("tool_exec")
        resp = await self.dialogue.handle_turn(self.session_id, text, confidence=confidence)
        tr.turn_id = resp.turn_id
        tr.llm_input_tokens = resp.input_tokens
        tr.llm_output_tokens = resp.output_tokens
        tr.end_stage("tool_exec")
        self.active_turn_id = resp.turn_id
        if resp.tool_used:
            self.turn_intents.add(resp.tool_used)
        if resp.tool_used == 'commit_staged_action':
            self.had_action = True
        if resp.escalated:
            self.was_escalated = True
            self.escalated_dept = resp.department or 'CASA_OPS'

        safe_transcript = redact_text(text, otp_pending=(prev_state == "OTP_PENDING")).text
        await self.send_json_safe({
            "type": "transcript.final",
            "turn_id": resp.turn_id,
            "text": safe_transcript,
            "detected_language": detected_language or resp.language,
            "confidence": confidence,
        })

        if resp.state != prev_state:
            await self.send_json_safe({
                "type": "fsm.transition",
                "from_state": prev_state,
                "to_state": resp.state,
                "reason": resp.tool_used or "TURN_UPDATE",
                "ts": _now_iso(),
            })

        await self.send_json_safe({
            "type": "assistant.text",
            "turn_id": resp.turn_id,
            "text": resp.reply_text,
            "language": resp.language,
            "citations": resp.citations,
            "disclaimer_applied": resp.disclaimer_applied,
            "nlu_engine": resp.nlu_engine,
        })

        if resp.escalated:
            await self.send_json_safe({
                "type": "handoff.triggered",
                "department": resp.department or "CASA_OPS",
                "interaction_id": self.interaction_id,
                "auth_status": prev_state,
            })

        gen_id = self.generation_id
        task = asyncio.create_task(self._stream_tts(resp, gen_id, tr))
        self._tts_task = task
        if wait_for_tts:
            await task
        return resp

    async def handle_pcm_frame(self, frame: bytes, *, wait_for_tts: bool = False) -> None:
        now_m = time.monotonic()
        if (now_m - self._flags_fetched_at) >= self._flags_ttl_sec:
            self._flags_cache = await self.fsm.get_flags()
            self._flags_fetched_at = now_m
        flags = self._flags_cache
        if flags.get("voice_enabled", "1") != "1":
            await self.send_json_safe({
                "type": "error",
                "code": "VOICE_DISABLED",
                "message": "Voice processing is temporarily paused by bank operations. Please use text or connect to a human agent.",
                "retryable": False,
            })
            return

        if (time.monotonic() - self._started_at) >= self.max_call_duration_sec:
            await self.send_json_safe({
                "type": "error",
                "code": "MAX_CALL_DURATION_REACHED",
                "message": "Maximum demo call duration reached.",
                "retryable": False,
            })
            return

        decision = self.vad.process_frame(frame, assistant_speaking=self.assistant_speaking)
        if decision.barge_in:
            await self.cancel_tts(emit_barge_in=True)
            await self.send_json_safe({"type": "vad.status", "speaking": True, "probability": decision.probability})
            return

        if decision.utterance_pcm:
            sess = await self.fsm.get_session(self.session_id)
            lang_hint = sess.get("preferred_lang", "auto")
            tr = TurnLatencyTracker(self.interaction_id, int(sess.get("current_turn", "0")) + 1)
            tr.audio_seconds = pcm_duration_sec(decision.utterance_pcm)
            tr.start_stage("stt_final")
            try:
                ev = await self.stt.transcribe_pcm(decision.utterance_pcm, language_hint=lang_hint)
            except Exception as exc:
                await self.send_json_safe({
                    "type": "error",
                    "code": "STT_UNAVAILABLE",
                    "message": f"Speech recognition temporarily unavailable: {exc}",
                    "retryable": True,
                })
                return
            tr.end_stage("stt_final")
            if ev.text.strip():
                await self.process_text_turn(
                    ev.text,
                    confidence=ev.confidence,
                    detected_language=ev.detected_language,
                    tracker=tr,
                    wait_for_tts=wait_for_tts,
                )

    async def handle_control_event(self, event: dict[str, Any], *, wait_for_tts: bool = False) -> None:
        etype = str(event.get("type") or "")
        if etype == "ping":
            await self.send_json_safe({"type": "pong", "ts": event.get("ts")})
        elif etype == "playback.offset":
            self.last_played_ms = int(event.get("played_ms") or 0)
        elif etype == "language.override":
            lang = str(event.get("language") or "hinglish")
            if lang in {"auto", "en-IN", "hi-IN", "hinglish"}:
                await self.fsm._guard(self.fsm.redis.hset(self.fsm.sess_key(self.session_id), "preferred_lang", lang))
        elif etype == "text.fallback":
            text = str(event.get("text") or "").strip()
            if text:
                await self.process_text_turn(text, confidence=1.0, wait_for_tts=wait_for_tts)
        else:
            await self.send_json_safe({
                "type": "error",
                "code": "INVALID_PAYLOAD",
                "message": f"Unsupported WebSocket control event '{etype}'.",
                "retryable": False,
            })


    def get_call_summary(self) -> dict[str, Any]:
        outcome = (
            "ESCALATED" if self.was_escalated else (
                "ACTION_DONE" if self.had_action else (
                    "ANSWERED" if self.active_turn_id > 0 else "ABANDONED"
                )
            )
        )
        avg_ttfa = int(round(sum(self.turn_ttfa_ms) / len(self.turn_ttfa_ms))) if self.turn_ttfa_ms else None
        p95_ttfa = None
        if self.turn_ttfa_ms:
            s = sorted(self.turn_ttfa_ms)
            idx = max(0, min(len(s) - 1, int(round(0.95 * len(s))) - 1))
            p95_ttfa = int(round(s[idx]))
        return {
            "outcome": outcome,
            "intents": sorted(self.turn_intents),
            "escalated_dept": self.escalated_dept,
            "avg_ttfa_ms": avg_ttfa,
            "p95_ttfa_ms": p95_ttfa,
            "est_cost_inr": round(self.total_est_cost_inr, 2),
        }

    async def cleanup(self) -> None:
        await self.cancel_tts(emit_barge_in=False)
        try:
            await self.fsm.handle_ws_reconnect(self.session_id)
        except Exception:
            pass
