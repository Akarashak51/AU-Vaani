"""Session lifecycle and isolated simulated OTP endpoints (docs/04_API_AND_WS_CONTRACT.md §2)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, get_fsm, get_otp_service, get_rate_limiter, require_session_token
from app.audit.handler import make_audit_hook
from app.audit.repository import AuditRepository
from app.config import Settings, get_settings
from app.control_plane.errors import RateLimitedError, ResourceNotFoundError
from app.control_plane.fsm import RedisFSM
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.db.session import get_db
from app.dialogue.factory import build_dialogue_manager
from app.escalation.handler import make_escalation_handler
from app.escalation.repository import EscalationRepository
from app.kb.handler import make_kb_handler
from app.kb.repository import KBRepository
from app.mock_bank.repository import MockBankRepository
from app.security.rate_limiter import RedisRateLimiter
from app.security.redactor import mask_cif
from app.security.session_token import make_session_token

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

DISCLOSURE_NOTICE = (
    "You are connected to AU Vaani, an AI prototype using simulated bank data for AUreka Hackathon. "
    "Please do not share real PINs, passwords, or CVVs."
)


class CreateSessionRequest(BaseModel):
    preferred_language: Literal["auto", "en-IN", "hi-IN", "hinglish"] = "auto"
    provider_stack: Literal["aws"] = "aws"
    consent_acknowledged: bool = True
    channel: Literal["WEB_SOFTPHONE", "TEXT_BENCHMARK"] = "WEB_SOFTPHONE"


class VerifyOTPRequest(BaseModel):
    otp: str = Field(..., min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


@router.post("")
async def create_session(
    body: CreateSessionRequest,
    request: Request,
    fsm: RedisFSM = Depends(get_fsm),
    limiter: RedisRateLimiter = Depends(get_rate_limiter),
    settings: Settings = Depends(get_settings),
) -> dict:
    # Demo/benchmark runs create many sessions from one IP, so local dev gets a higher ceiling.
    per_min = 120 if settings.app_env == "local" else 5
    if not await limiter.allow_custom(f"sess:{client_ip(request)}", per_min, 60):
        raise RateLimitedError("Too many active session requests. Please wait a moment.")

    sess = await fsm.create_session(
        preferred_language=body.preferred_language,
        provider_stack=body.provider_stack,
        consent_granted=body.consent_acknowledged,
    )
    sid = sess["session_id"]
    ws_token = make_session_token(settings.ws_jwt_secret, sid, sess["interaction_id"])
    return {
        "session_id": sid,
        "interaction_id": sess["interaction_id"],
        "state": sess["state"],
        "provider_stack": sess["provider_stack"],
        "ws_url": f"/ws/call/{sid}",
        "ws_token": ws_token,
        "integration_mode": settings.integration_mode,
        "disclosure_notice": DISCLOSURE_NOTICE,
        "created_at": sess["created_at"],
    }


@router.get("/{session_id}")
async def get_session_status(
    session_id: str,
    _auth: dict = Depends(require_session_token),
    fsm: RedisFSM = Depends(get_fsm),
    settings: Settings = Depends(get_settings),
) -> dict:
    sess = await fsm.get_session(session_id)
    slots = await fsm.get_slots(session_id)
    raw_cif = sess.get("verified_cif_id", "")
    return {
        "session_id": session_id,
        "interaction_id": sess["interaction_id"],
        "state": sess["state"],
        "cif_masked": mask_cif(raw_cif) if raw_cif else None,
        "customer_display_name": sess.get("customer_display_name") or None,
        "preferred_language": sess.get("preferred_lang", "auto"),
        "current_turn": int(sess.get("current_turn", "0")),
        "provider_stack": sess.get("provider_stack", settings.provider_stack),
        "active_slots": slots,
        "integration_mode": settings.integration_mode,
    }


@router.post("/{session_id}/end")
async def end_session(
    session_id: str,
    _auth: dict = Depends(require_session_token),
    fsm: RedisFSM = Depends(get_fsm),
    settings: Settings = Depends(get_settings),
) -> dict:
    closed = await fsm.close_session(session_id)
    return {
        "session_id": session_id,
        "interaction_id": closed["interaction_id"],
        "state": closed["state"],
        "closed_at": closed.get("closed_at"),
        "integration_mode": settings.integration_mode,
    }


@router.post("/{session_id}/auth/verify-otp")
async def verify_otp_isolated(
    session_id: str,
    body: VerifyOTPRequest,
    request: Request,
    _auth: dict = Depends(require_session_token),
    limiter: RedisRateLimiter = Depends(get_rate_limiter),
    settings: Settings = Depends(get_settings),
    otp_service: IsolatedOTPService = Depends(get_otp_service),
) -> dict:
    """Isolated OTP verification endpoint — bypasses LLM message history completely."""
    per_5min = 200 if settings.app_env == "local" else 20
    if not await limiter.allow_custom(f"otpverify:{client_ip(request)}", per_5min, 300):
        raise RateLimitedError("Too many verification attempts. Please wait a few minutes.")
    return await otp_service.verify_otp(session_id, body.otp)


class TextMessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


@router.post("/{session_id}/message")
async def send_text_message(
    session_id: str,
    body: TextMessageRequest,
    _auth: dict = Depends(require_session_token),
    fsm: RedisFSM = Depends(get_fsm),
    otp_service: IsolatedOTPService = Depends(get_otp_service),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Process one conversational text turn via DialogueManager -> PolicyGateway (for testing & accessibility)."""
    bank_repo = MockBankRepository(db)
    kb_repo = KBRepository(db, embed_mode=settings.kb_embed_mode, aws_region=settings.aws_region)
    iid = _auth['interaction_id']
    audit_repo = AuditRepository(db)
    esc_repo = EscalationRepository(db)
    await audit_repo.ensure_interaction(iid, language_primary=_auth.get('preferred_lang'))
    gw = PolicyGateway(
        fsm,
        otp_service,
        bank_repo,
        kb_handler=make_kb_handler(kb_repo),
        escalation_handler=make_escalation_handler(esc_repo),
        audit_hook=make_audit_hook(audit_repo, session_to_interaction=lambda _s: iid),
    )
    dm = build_dialogue_manager(fsm, gw, settings)
    resp = await dm.handle_turn(session_id, body.text, confidence=body.confidence)
    return resp.to_dict()


class SampleAudioRequest(BaseModel):
    recording_id: Literal["Rec1", "Rec2_Eng", "Rec3_Eng_Hin"]
    use_mock_stt: bool = False


@router.post("/{session_id}/sample-audio")
async def replay_sample_audio(
    session_id: str,
    body: SampleAudioRequest,
    _auth: dict = Depends(require_session_token),
    fsm: RedisFSM = Depends(get_fsm),
    otp_service: IsolatedOTPService = Depends(get_otp_service),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Replay an approved UC3 sample recording (Rec1, Rec2_Eng, Rec3_Eng_Hin) through STT + Dialogue."""
    from app.providers.factory import build_voice_providers
    from app.voice.audio import load_audio_as_pcm16k

    raw_dir = Path("data/raw").resolve()
    candidates = [
        raw_dir / f"{body.recording_id}.wav",
        raw_dir / f"{body.recording_id}.m4a",
        raw_dir / "audio" / f"{body.recording_id}.wav",
        raw_dir / "audio" / f"{body.recording_id}.m4a",
        raw_dir / "Recordings" / f"{body.recording_id}.m4a",
    ]
    audio_path = next((p for p in candidates if p.is_file() and raw_dir in p.parents), None)
    if audio_path is None:
        raise ResourceNotFoundError(
            f"Official sample recording '{body.recording_id}' (.wav or .m4a) not found in data/raw/."
        )

    pcm = load_audio_as_pcm16k(audio_path)
    use_mock = body.use_mock_stt and settings.app_env == "local"
    stt, llm, _tts = build_voice_providers(settings, use_mock=use_mock)
    ev = await stt.transcribe_pcm(pcm, language_hint="auto")

    bank_repo = MockBankRepository(db)
    kb_repo = KBRepository(db, embed_mode=settings.kb_embed_mode, aws_region=settings.aws_region)
    iid = _auth['interaction_id']
    audit_repo = AuditRepository(db)
    esc_repo = EscalationRepository(db)
    await audit_repo.ensure_interaction(iid, language_primary=_auth.get('preferred_lang'))
    gw = PolicyGateway(
        fsm,
        otp_service,
        bank_repo,
        kb_handler=make_kb_handler(kb_repo),
        escalation_handler=make_escalation_handler(esc_repo),
        audit_hook=make_audit_hook(audit_repo, session_to_interaction=lambda _s: iid),
    )
    dm = build_dialogue_manager(fsm, gw, settings, llm=llm, force_mock=use_mock)
    resp = await dm.handle_turn(session_id, ev.text, confidence=ev.confidence)
    from app.security.redactor import redact_text
    safe_text = redact_text(ev.text, otp_pending=(resp.state == "OTP_PENDING")).text
    return {"recording_id": body.recording_id, "transcript": safe_text, "confidence": ev.confidence, **resp.to_dict()}
