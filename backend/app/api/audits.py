"""Audit explorer, SHA-256 chain verifier, export & DPDP erasure routes (API Contract §2)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin_token, require_supervisor_token
from app.audit.repository import AuditRepository
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/audits", tags=["audits"], dependencies=[Depends(require_supervisor_token)])
privacy_router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"], dependencies=[Depends(require_admin_token)])


@router.get("")
async def list_audits(
    language: str | None = Query(None),
    outcome: Literal["ANSWERED", "ACTION_DONE", "ESCALATED", "ABANDONED"] | None = Query(None),
    escalated: bool | None = Query(None),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await AuditRepository(db).list_interactions(
        language=language, outcome=outcome, escalated=escalated, limit=limit, offset=offset
    )


@router.get("/export")
async def export_audits(
    fmt: Literal["json", "csv"] = Query("json", alias="format"),
    limit: int = Query(200, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
) -> Response:
    media_type, body = await AuditRepository(db).export_interactions(fmt=fmt, limit=limit)
    ext = "csv" if fmt == "csv" else "json"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="au-vaani-audits.{ext}"'},
    )


@router.get("/{interaction_id}")
async def get_audit_timeline(interaction_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    return await AuditRepository(db).get_interaction_timeline(interaction_id)


@router.get("/{interaction_id}/verify")
async def verify_audit_chain(interaction_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    return await AuditRepository(db).verify_chain(interaction_id)


class ErasureRequest(BaseModel):
    interaction_id: str = Field(..., pattern=r"^AUV-[0-9]{8}-[0-9]{5}$")
    reason: str = Field(default="Data Principal erasure request (DPDP Act 2023)", min_length=3, max_length=160)


@privacy_router.post("/erasure-request")
async def request_erasure(body: ErasureRequest, db: AsyncSession = Depends(get_db)) -> dict:
    return await AuditRepository(db).record_erasure_request(body.interaction_id, body.reason)
