"""Friction analytics summary endpoint (Task 6, FR-32)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_supervisor_token
from app.audit.repository import AuditRepository
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"], dependencies=[Depends(require_supervisor_token)])


@router.get("/summary")
async def analytics_summary(db: AsyncSession = Depends(get_db)) -> dict:
    return await AuditRepository(db).get_analytics_summary()
