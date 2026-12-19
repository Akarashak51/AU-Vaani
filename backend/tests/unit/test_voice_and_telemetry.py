"""Offline unit & async tests for Step 5 voice pipeline, VAD barge-in, circuit breaker & telemetry."""
from __future__ import annotations

import asyncio
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from typing import Any

from app.control_plane.fsm import RedisFSM
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.dialogue.manager import DialogueManager
from app.kb.handler import make_kb_handler
from app.providers.circuit_breaker import CircuitBreaker, CircuitOpenError
from app.providers.mock import MockSTTProvider, MockTTSProvider
from app.telemetry.metrics import TurnLatencyTracker, estimate_aws_turn_cost_inr
from app.voice.audio import FRAME_BYTES, FRAME_SAMPLES, SAMPLE_RATE, load_wav_as_pcm16k, slice_pcm_frames
from app.voice.chunker import ClauseChunker
from app.voice.session_handler import VoiceSessionHandler
from app.voice.vad import VoiceActivityDetector
from tests.unit.test_dialogue_journeys import _FakeBankRepo, _FakeKBRepo, _InMemoryRedis


def _make_frame(amplitude: int) -> bytes:
    return struct.pack(f"<{FRAME_SAMPLES}h", *([amplitude] * FRAME_SAMPLES))


class _FakeWebSocket:
    def __init__(self) -> None:
        self.json_events: list[dict[str, Any]] = []
        self.audio_chunks: list[bytes] = []

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.json_events.append(payload)

    async def send_bytes(self, data: bytes) -> None:
        self.audio_chunks.append(data)


class TestAudioVADChunkerTelemetry(unittest.TestCase):
    def test_clause_chunker_english_devanagari_and_comma(self) -> None:
        clauses = ClauseChunker.split_text("Hello there! नमस्ते जी। This is a sufficiently long banking clause with eight words, and here it ends.")
        self.assertEqual(len(clauses), 4)
        self.assertEqual(clauses[0], "Hello there!")
        self.assertEqual(clauses[1], "नमस्ते जी।")
        self.assertTrue(clauses[2].endswith(","))

    def test_slice_and_load_wav_resamples_stereo_8k_to_mono_16k(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "sample.wav"
            with wave.open(str(wav_p), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(8000)
                # 800 stereo frames = 0.1 s -> resampled to 1600 mono frames = 3200 bytes
                wf.writeframes(struct.pack("<1600h", *([1000, -1000] * 800)))
            pcm = load_wav_as_pcm16k(wav_p)
            self.assertEqual(len(pcm), int(0.1 * SAMPLE_RATE) * 2)
            frames = slice_pcm_frames(pcm, pad_last=True)
            self.assertTrue(all(len(f) == FRAME_BYTES for f in frames))

    def test_vad_rejects_short_cough_and_triggers_barge_in_on_6_frames(self) -> None:
        vad = VoiceActivityDetector(threshold=0.65, barge_in_frames=6, pre_roll_frames=10, silence_frames=3)
        loud = _make_frame(12000)
        quiet = _make_frame(0)

        # Transient 2-frame cough while assistant speaks must NOT barge in
        self.assertFalse(vad.process_frame(loud, assistant_speaking=True).barge_in)
        self.assertFalse(vad.process_frame(loud, assistant_speaking=True).barge_in)
        self.assertFalse(vad.process_frame(quiet, assistant_speaking=True).barge_in)

        # Sustained 6 loud frames triggers barge-in on frame 6
        for i in range(5):
            self.assertFalse(vad.process_frame(loud, assistant_speaking=True).barge_in, f"Too early at frame {i+1}")
        d6 = vad.process_frame(loud, assistant_speaking=True)
        self.assertTrue(d6.barge_in)

        # 3 quiet frames flush the buffered utterance including pre-roll
        vad.process_frame(quiet)
        vad.process_frame(quiet)
        df = vad.process_frame(quiet)
        self.assertIsNotNone(df.utterance_pcm)
        assert df.utterance_pcm is not None
        self.assertGreaterEqual(len(df.utterance_pcm), 6 * FRAME_BYTES)

    def test_telemetry_tracker_emf_and_cost(self) -> None:
        tr = TurnLatencyTracker("AUV-20261213-10001", turn_id=1)
        tr.audio_seconds = 6.0
        tr.tts_chars = 150
        tr.start_stage("tool_exec")
        tr.end_stage("tool_exec")
        tr.mark_first_audio()
        ev = tr.to_ws_event()
        self.assertEqual(ev["type"], "metrics.turn")
        self.assertGreater(ev["est_cost_inr"], 0.0)
        emf = tr.to_cloudwatch_emf()
        self.assertEqual(emf["_aws"]["CloudWatchMetrics"][0]["Namespace"], "AUVaani/Voice")
        json.dumps(emf)
        self.assertGreater(estimate_aws_turn_cost_inr(audio_seconds=180, tts_chars=1500), 0.0)


class TestCircuitBreakerAndVoiceSession(unittest.IsolatedAsyncioTestCase):
    async def test_circuit_breaker_opens_and_recovers(self) -> None:
        cb = CircuitBreaker("test", failure_threshold=3, recovery_sec=0.05)

        async def boom() -> None:
            raise RuntimeError("upstream down")

        for _ in range(3):
            with self.assertRaises(RuntimeError):
                await cb.call(boom)
        self.assertTrue(cb.is_open)
        with self.assertRaises(CircuitOpenError):
            await cb.call(boom)

        await asyncio.sleep(0.06)
        self.assertFalse(cb.is_open)

        async def ok() -> str:
            return "ok"

        self.assertEqual(await cb.call(ok), "ok")

    async def test_ws_text_fallback_emits_full_contract_sequence(self) -> None:
        redis = _InMemoryRedis()
        fsm = RedisFSM(redis)
        otp = IsolatedOTPService(fsm, "a" * 64)
        gw = PolicyGateway(fsm, otp, _FakeBankRepo(), kb_handler=make_kb_handler(_FakeKBRepo()))
        dm = DialogueManager(fsm, gw)
        sess = await fsm.create_session()
        ws = _FakeWebSocket()
        handler = VoiceSessionHandler(
            websocket=ws,
            session_id=sess["session_id"],
            interaction_id=sess["interaction_id"],
            fsm=fsm,
            dialogue=dm,
            stt=MockSTTProvider(),
            tts=MockTTSProvider(),
        )
        await handler.handle_control_event({"type": "ping", "ts": 123})
        self.assertEqual(ws.json_events[-1], {"type": "pong", "ts": 123})

        await handler.handle_control_event({"type": "text.fallback", "text": "Zero-balance account kaunsa hai?"}, wait_for_tts=True)
        types = [e["type"] for e in ws.json_events]
        for expected in ("transcript.final", "assistant.text", "tts.start", "tts.end", "metrics.turn"):
            self.assertIn(expected, types)
        self.assertGreater(len(ws.audio_chunks), 0)

    async def test_ws_barge_in_cancels_active_tts_and_increments_generation(self) -> None:
        redis = _InMemoryRedis()
        fsm = RedisFSM(redis)
        otp = IsolatedOTPService(fsm, "a" * 64)
        gw = PolicyGateway(fsm, otp, _FakeBankRepo(), kb_handler=make_kb_handler(_FakeKBRepo()))
        dm = DialogueManager(fsm, gw)
        sess = await fsm.create_session()
        ws = _FakeWebSocket()
        handler = VoiceSessionHandler(
            websocket=ws,
            session_id=sess["session_id"],
            interaction_id=sess["interaction_id"],
            fsm=fsm,
            dialogue=dm,
            stt=MockSTTProvider(),
            tts=MockTTSProvider(chunk_delay_sec=0.05),
            vad=VoiceActivityDetector(threshold=0.65, barge_in_frames=3),
        )
        await handler.process_text_turn("Zero-balance account kaunsa hai?", wait_for_tts=False)
        await asyncio.sleep(0.01)
        self.assertTrue(handler.assistant_speaking)

        loud = _make_frame(14000)
        for _ in range(3):
            await handler.handle_pcm_frame(loud)

        self.assertEqual(handler.generation_id, 1)
        self.assertFalse(handler.assistant_speaking)
        self.assertTrue(any(e["type"] == "barge_in" for e in ws.json_events))
        await handler.cleanup()

    async def test_fraud_with_mobile_while_unverified_escalates_immediately(self) -> None:
        """Regression test for v0.4.1 manager.py Step 1b edge case."""
        redis = _InMemoryRedis()
        fsm = RedisFSM(redis)
        otp = IsolatedOTPService(fsm, "a" * 64)
        gw = PolicyGateway(fsm, otp, _FakeBankRepo(), kb_handler=make_kb_handler(_FakeKBRepo()))
        dm = DialogueManager(fsm, gw)
        sid = (await fsm.create_session())["session_id"]

        resp = await dm.handle_turn(sid, "Fraud on my card, mobile 9876543210, agent please")
        self.assertTrue(resp.escalated)
        self.assertEqual(resp.department, "CARDS_AND_FRAUD")
        self.assertEqual(resp.state, "ESCALATED")


    async def test_ws_transcript_final_redacts_spoken_pin_and_otp(self) -> None:
        """Regression test (v0.5.1): raw PIN/OTP must never leak in transcript.final WS frames."""
        redis = _InMemoryRedis()
        fsm = RedisFSM(redis)
        otp = IsolatedOTPService(fsm, "a" * 64)
        gw = PolicyGateway(fsm, otp, _FakeBankRepo(), kb_handler=make_kb_handler(_FakeKBRepo()))
        dm = DialogueManager(fsm, gw)
        sess = await fsm.create_session()
        ws = _FakeWebSocket()
        handler = VoiceSessionHandler(
            websocket=ws,
            session_id=sess["session_id"],
            interaction_id=sess["interaction_id"],
            fsm=fsm,
            dialogue=dm,
            stt=MockSTTProvider(),
            tts=MockTTSProvider(),
        )
        await handler.handle_control_event({"type": "text.fallback", "text": "Mera ATM PIN 4321 hai"}, wait_for_tts=True)
        finals = [e["text"] for e in ws.json_events if e["type"] == "transcript.final"]
        self.assertTrue(finals)
        self.assertNotIn("4321", finals[-1])
        self.assertIn("[REDACTED_CREDENTIAL]", finals[-1])

    async def test_ws_voice_enabled_kill_switch_blocks_pcm_frames(self) -> None:
        """Regression test (v0.5.1): voice_enabled=0 pauses binary PCM processing."""
        redis = _InMemoryRedis()
        fsm = RedisFSM(redis)
        await fsm.update_flags({"voice_enabled": False})
        otp = IsolatedOTPService(fsm, "a" * 64)
        gw = PolicyGateway(fsm, otp, _FakeBankRepo(), kb_handler=make_kb_handler(_FakeKBRepo()))
        dm = DialogueManager(fsm, gw)
        sess = await fsm.create_session()
        ws = _FakeWebSocket()
        handler = VoiceSessionHandler(
            websocket=ws,
            session_id=sess["session_id"],
            interaction_id=sess["interaction_id"],
            fsm=fsm,
            dialogue=dm,
            stt=MockSTTProvider(),
            tts=MockTTSProvider(),
        )
        await handler.handle_pcm_frame(_make_frame(12000))
        self.assertEqual(ws.json_events[-1]["type"], "error")
        self.assertEqual(ws.json_events[-1]["code"], "VOICE_DISABLED")

if __name__ == "__main__":
    unittest.main()
