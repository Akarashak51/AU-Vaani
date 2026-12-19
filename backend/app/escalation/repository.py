"""Async PostgreSQL repository for the warm-handoff `escalations` queue (ADR-004)."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.repository import AuditRepository, _iso_utc
from app.control_plane.errors import ResourceNotFoundError
from app.db.models import Escalation
from app.escalation.packet import VALID_DEPARTMENTS

INTEGRATION_MODE = "SIMULATED_MOCK_BANK"


class EscalationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create_escalation(self, packet: dict[str, Any]) -> dict[str, Any]:
        iid = str(packet["interaction_id"])
        audit_repo = AuditRepository(self.db)
        await audit_repo.ensure_interaction(iid, language_primary=packet.get("preferred_language"))

        row = Escalation(
            interaction_id=iid,
            department=packet["department"],
            status="OPEN",
            priority=packet.get("priority", "NORMAL"),
            trigger_reason=str(packet.get("trigger_reason") or "CUSTOMER_REQUEST")[:64],
            summary_bullets=list(packet.get("summary_bullets") or []),
            actions_completed=list(packet.get("actions_completed") or []),
            recommended_next_step=packet.get("recommended_next_step"),
        )
        self.db.add(row)
        await self.db.flush()
        await audit_repo.finalize_interaction(
            iid,
            outcome="ESCALATED",
            auth_outcome=packet.get("auth_status"),
            cif_masked=packet.get("cif_masked"),
            escalated_dept=packet["department"],
        )
        return {**packet, "escalation_id": row.escalation_id, "status": row.status}

    async def list_escalations(
        self,
        *,
        department: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        stmt = select(Escalation)
        if department and department.upper() in VALID_DEPARTMENTS:
            stmt = stmt.where(Escalation.department == department.upper())
        if status and status.upper() in {"OPEN", "ACKNOWLEDGED", "RESOLVED"}:
            stmt = stmt.where(Escalation.status == status.upper())
        rows = (
            await self.db.execute(stmt.order_by(desc(Escalation.created_at)).limit(max(1, min(limit, 100))))
        ).scalars().all()
        return {
            "integration_mode": INTEGRATION_MODE,
            "count": len(rows),
            "items": [
                {
                    "escalation_id": r.escalation_id,
                    "interaction_id": r.interaction_id,
                    "created_at": _iso_utc(r.created_at),
                    "updated_at": _iso_utc(r.updated_at),
                    "department": r.department,
                    "status": r.status,
                    "priority": r.priority,
                    "trigger_reason": r.trigger_reason,
                    "summary_bullets": list(r.summary_bullets or []),
                    "actions_completed": list(r.actions_completed or []),
                    "recommended_next_step": r.recommended_next_step,
                }
                for r in rows
            ],
        }

    async def acknowledge_escalation(self, interaction_id: str, new_status: str = "ACKNOWLEDGED") -> dict[str, Any]:
        stmt = select(Escalation).where(Escalation.interaction_id == interaction_id).order_by(desc(Escalation.created_at)).limit(1)
        row = (await self.db.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise ResourceNotFoundError(f"No escalation ticket found for interaction '{interaction_id}'.")
        row.status = new_status if new_status in {"ACKNOWLEDGED", "RESOLVED"} else "ACKNOWLEDGED"
        row.updated_at = dt.datetime.now(dt.UTC)
        await self.db.commit()
        return {
            "integration_mode": INTEGRATION_MODE,
            "escalation_id": row.escalation_id,
            "interaction_id": row.interaction_id,
            "department": row.department,
            "status": row.status,
            "updated_at": _iso_utc(row.updated_at),
        }
