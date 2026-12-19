"""Runtime kill-switch flags endpoint (docs/10_RUNBOOK_DEPLOYMENT.md §6)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_fsm, require_admin_token
from app.control_plane.fsm import RedisFSM

router = APIRouter(prefix="/api/v1/admin", tags=["admin"], dependencies=[Depends(require_admin_token)])


class UpdateFlagsRequest(BaseModel):
    voice_enabled: bool | None = None
    card_writes_enabled: bool | None = None
    active_provider: Literal["aws"] | None = None
    kb_strict_mode: bool | None = None


@router.patch("/flags")
async def update_flags(body: UpdateFlagsRequest, fsm: RedisFSM = Depends(get_fsm)) -> dict:
    updates = body.model_dump(exclude_none=True)
    flags = await fsm.update_flags(updates)
    return {"status": "updated", "flags": flags}
