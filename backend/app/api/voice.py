"""Bidirectional WebSocket voice endpoint (`/ws/call/{session_id}`)."""
from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis

from app.audit.handler import make_audit_hook
from app.audit.repository import AuditRepository
from app.config import get_settings
from app.control_plane.errors import ResourceNotFoundError
from app.control_plane.fsm import RedisFSM
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.db.session import AsyncSessionLocal
from app.dialogue.factory import build_dialogue_manager
from app.escalation.handler import make_escalation_handler
from app.escalation.repository import EscalationRepository
from app.kb.handler import make_kb_handler
from app.kb.repository import KBRepository
from app.mock_bank.repository import MockBankRepository
from app.providers.factory import build_voice_providers
from app.security.session_token import make_session_token, tokens_match
from app.voice.session_handler import VoiceSessionHandler
from app.voice.vad import VoiceActivityDetector

router = APIRouter(tags=["voice"])


def _extract_ws_token(websocket: WebSocket) -> tuple[str, str | None]:
    proto_hdr = websocket.headers.get("sec-websocket-protocol", "")
    parts = [p.strip() for p in proto_hdr.split(",") if p.strip()]
    if len(parts) >= 2 and parts[0] == "auv.v1":
        return parts[1], "auv.v1"
    return websocket.query_params.get("token", ""), None


@router.websocket("/ws/call/{session_id}")
async def call_websocket(websocket: WebSocket, session_id: str) -> None:
    settings = get_settings()
    token, chosen_proto = _extract_ws_token(websocket)
    redis_client = Redis.from_url(settings.redis_url, socket_connect_timeout=0.5, socket_timeout=1.0)
    fsm = RedisFSM(redis_client)

    try:
        try:
            sess = await fsm.get_session(session_id)
        except ResourceNotFoundError:
            await websocket.close(code=4401)
            return

        expected = make_session_token(settings.ws_jwt_secret, session_id, sess["interaction_id"])
        if not token or not tokens_match(expected, token):
            await websocket.close(code=4401)
            return

        flags = await fsm.get_flags()
        if flags.get("voice_enabled", "1") != "1":
            await websocket.close(code=1013, reason="VOICE_DISABLED")
            return

        await websocket.accept(subprotocol=chosen_proto)
        await fsm.handle_ws_reconnect(session_id)

        use_mock = websocket.query_params.get("mock") == "1" and settings.app_env == "local"
        stt, llm, tts = build_voice_providers(settings, use_mock=use_mock)
        otp_service = IsolatedOTPService(fsm, settings.server_pepper_hex)

        async with AsyncSessionLocal() as db:
            bank_repo = MockBankRepository(db)
            kb_repo = KBRepository(db, embed_mode=settings.kb_embed_mode, aws_region=settings.aws_region)
            holder: dict[str, VoiceSessionHandler] = {}

            async def _sms_bridge(payload: dict) -> None:
                if "h" in holder:
                    await holder["h"].emit_isolated_sms(payload)

            audit_repo = AuditRepository(db)
            esc_repo = EscalationRepository(db)
            await audit_repo.ensure_interaction(sess['interaction_id'], language_primary=sess.get('preferred_lang'))
            # Commit now: otherwise this long-lived WS transaction holds the new row's unique key
            # and every HTTP request touching the same interaction (e.g. sample-audio) blocks until hang-up.
            await db.commit()
            gw = PolicyGateway(
                fsm,
                otp_service,
                bank_repo,
                kb_handler=make_kb_handler(kb_repo),
                escalation_handler=make_escalation_handler(esc_repo),
                audit_hook=make_audit_hook(audit_repo, session_to_interaction=lambda _s: sess['interaction_id']),
                emit_isolated_sms=_sms_bridge,
            )
            dm = build_dialogue_manager(fsm, gw, settings, llm=llm, force_mock=use_mock)
            vad = VoiceActivityDetector(
                threshold=settings.vad_speech_threshold,
                barge_in_frames=settings.vad_barge_in_frames,
            )
            handler = VoiceSessionHandler(
                websocket=websocket,
                session_id=session_id,
                interaction_id=sess["interaction_id"],
                fsm=fsm,
                dialogue=dm,
                stt=stt,
                tts=tts,
                vad=vad,
                max_call_duration_sec=settings.max_call_duration_sec,
            )
            holder["h"] = handler

            await handler.send_json_safe({
                "type": "session.ready",
                "session_id": session_id,
                "interaction_id": sess["interaction_id"],
                "state": sess["state"],
                "provider_stack": settings.provider_stack,
            })

            try:
                while True:
                    msg = await websocket.receive()
                    if msg.get("type") == "websocket.disconnect":
                        break
                    if msg.get("bytes") is not None:
                        await handler.handle_pcm_frame(msg["bytes"])
                    elif msg.get("text") is not None:
                        try:
                            event = json.loads(msg["text"])
                        except json.JSONDecodeError:
                            await handler.send_json_safe({
                                "type": "error",
                                "code": "INVALID_PAYLOAD",
                                "message": "Malformed JSON frame.",
                                "retryable": False,
                            })
                            continue
                        if isinstance(event, dict):
                            await handler.handle_control_event(event)
            except WebSocketDisconnect:
                pass
            finally:
                await handler.cleanup()
                try:
                    final_sess = await fsm.get_session(session_id)
                    summary = handler.get_call_summary()
                    raw_cif = final_sess.get('verified_cif_id', '')
                    from app.security.redactor import mask_cif
                    await audit_repo.finalize_interaction(
                        sess['interaction_id'],
                        outcome=summary['outcome'],
                        auth_outcome=final_sess.get('state'),
                        cif_masked=mask_cif(raw_cif) if raw_cif else None,
                        language_primary=final_sess.get('preferred_lang'),
                        escalated_dept=summary['escalated_dept'],
                        intents=summary['intents'],
                        avg_ttfa_ms=summary['avg_ttfa_ms'],
                        p95_ttfa_ms=summary['p95_ttfa_ms'],
                        est_cost_inr=summary['est_cost_inr'],
                    )
                except Exception:
                    pass
    finally:
        await redis_client.aclose()
