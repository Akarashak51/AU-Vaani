"""Supervisor warm-handoff queue REST routes and live `/ws/supervisor` feed (API Contract §§2, 4)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_supervisor_token
from app.config import get_settings
from app.db.session import get_db
from app.escalation.hub import supervisor_hub
from app.escalation.repository import EscalationRepository
from app.security.session_token import tokens_match

router = APIRouter(tags=["supervisor"])


@router.get("/api/v1/supervisor/escalations", dependencies=[Depends(require_supervisor_token)])
async def list_escalations(
    department: Literal["CARDS_AND_FRAUD", "LOANS_AND_EMI", "CASA_OPS", "WEALTH_INSURANCE_MF"] | None = Query(None),
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"] | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await EscalationRepository(db).list_escalations(department=department, status=status, limit=limit)


class AckEscalationRequest(BaseModel):
    status: Literal["ACKNOWLEDGED", "RESOLVED"] = "ACKNOWLEDGED"


@router.post("/api/v1/supervisor/escalations/{interaction_id}/ack", dependencies=[Depends(require_supervisor_token)])
async def ack_escalation(
    interaction_id: str,
    body: AckEscalationRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    target_status = body.status if body is not None else "ACKNOWLEDGED"
    updated = await EscalationRepository(db).acknowledge_escalation(interaction_id, new_status=target_status)
    await supervisor_hub.broadcast("escalation.updated", updated)
    return updated


@router.websocket("/ws/supervisor")
async def supervisor_websocket(websocket: WebSocket) -> None:
    settings = get_settings()
    token = websocket.query_params.get("token", "")
    auth_hdr = websocket.headers.get("authorization", "")
    if not token and auth_hdr.lower().startswith("bearer "):
        token = auth_hdr[7:]
    if not token or not (
        tokens_match(settings.demo_supervisor_token, token) or tokens_match(settings.demo_admin_token, token)
    ):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    await supervisor_hub.connect(websocket)
    try:
        await websocket.send_json({
            "type": "supervisor.connected",
            "active_supervisors": supervisor_hub.connection_count,
        })
        while True:
            msg = await websocket.receive_text()
            if msg.strip() == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await supervisor_hub.disconnect(websocket)
