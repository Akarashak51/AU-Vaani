"""Async PostgreSQL repository for `interactions`, `audit_events`, and reporting (ADR-004)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.hasher import GENESIS_HASH, compute_event_hash, verify_event_chain
from app.control_plane.errors import ResourceNotFoundError
from app.db.models import AuditEvent, Escalation, Interaction
from app.security.redactor import redact_dict, redact_text

VALID_ACTORS = frozenset({"CALLER", "AGENT", "POLICY_GATEWAY", "MOCK_BANK", "SYSTEM"})
VALID_OUTCOMES = frozenset({"ANSWERED", "ACTION_DONE", "ESCALATED", "ABANDONED"})
INTEGRATION_MODE = "SIMULATED_MOCK_BANK"


def _iso_utc(val: dt.datetime | None) -> str | None:
    if val is None:
        return None
    if val.tzinfo is None:
        val = val.replace(tzinfo=dt.UTC)
    return val.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


class AuditRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def ensure_interaction(
        self,
        interaction_id: str,
        *,
        language_primary: str | None = None,
        consent_granted: bool = True,
    ) -> Interaction:
        existing = await self.db.get(Interaction, interaction_id)
        if existing is not None:
            return existing
        # Race-safe: the WebSocket handler and HTTP endpoints may create the row concurrently.
        await self.db.execute(
            pg_insert(Interaction)
            .values(
                interaction_id=interaction_id,
                language_primary=language_primary,
                consent_granted=consent_granted,
                intents=[],
                pii_redacted=True,
            )
            .on_conflict_do_nothing(index_elements=["interaction_id"])
        )
        await self.db.flush()
        row = await self.db.get(Interaction, interaction_id)
        if row is None:  # pragma: no cover - conflict row not visible in this snapshot
            row = (
                await self.db.execute(select(Interaction).where(Interaction.interaction_id == interaction_id))
            ).scalar_one()
        return row

    async def append_event(
        self,
        *,
        interaction_id: str,
        event_type: str,
        actor: str = "SYSTEM",
        payload_masked: dict[str, Any] | None = None,
        turn_id: int | None = None,
        latency_ms: int | None = None,
        commit: bool = True,
    ) -> dict[str, Any]:
        """Append a PII-redacted, hash-chained audit event (serialized per interaction via advisory lock)."""
        await self.ensure_interaction(interaction_id)
        await self.db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:iid))"), {"iid": interaction_id})

        last_stmt = (
            select(AuditEvent.seq, AuditEvent.event_hash)
            .where(AuditEvent.interaction_id == interaction_id)
            .order_by(desc(AuditEvent.seq))
            .limit(1)
        )
        last_row = (await self.db.execute(last_stmt)).first()
        if last_row is None:
            seq = 0
            prev_hash = GENESIS_HASH
        else:
            seq = int(last_row[0]) + 1
            prev_hash = str(last_row[1]).strip()

        clean_actor = actor if actor in VALID_ACTORS else "SYSTEM"
        safe_payload = redact_dict(payload_masked or {})
        now_dt = dt.datetime.now(dt.UTC).replace(microsecond=0)
        ts_iso = _iso_utc(now_dt) or ""
        event_hash = compute_event_hash(
            prev_hash,
            seq=seq,
            ts_iso=ts_iso,
            event_type=event_type[:48],
            actor=clean_actor,
            payload_masked=safe_payload,
        )

        ev = AuditEvent(
            interaction_id=interaction_id,
            seq=seq,
            ts=now_dt,
            event_type=event_type[:48],
            turn_id=turn_id,
            actor=clean_actor,
            payload_masked=safe_payload,
            latency_ms=max(0, int(latency_ms)) if latency_ms is not None else None,
            prev_hash=prev_hash,
            event_hash=event_hash,
        )
        self.db.add(ev)

        inter = await self.db.get(Interaction, interaction_id)
        if inter is not None:
            inter.tail_hash = event_hash

        if commit:
            await self.db.commit()
        else:
            await self.db.flush()

        return {
            "interaction_id": interaction_id,
            "seq": seq,
            "ts": ts_iso,
            "event_type": ev.event_type,
            "actor": clean_actor,
            "prev_hash": prev_hash,
            "event_hash": event_hash,
        }

    async def finalize_interaction(
        self,
        interaction_id: str,
        *,
        outcome: str,
        auth_outcome: str | None = None,
        cif_masked: str | None = None,
        language_primary: str | None = None,
        escalated_dept: str | None = None,
        intents: list[str] | None = None,
        avg_ttfa_ms: int | None = None,
        p95_ttfa_ms: int | None = None,
        est_cost_inr: float | None = None,
    ) -> None:
        inter = await self.ensure_interaction(interaction_id)
        inter.ended_at = dt.datetime.now(dt.UTC)
        if outcome in VALID_OUTCOMES:
            inter.outcome = outcome
        if auth_outcome:
            inter.auth_outcome = auth_outcome[:24]
        if cif_masked:
            inter.cif_masked = cif_masked[:32]
        if language_primary:
            inter.language_primary = language_primary[:16]
        if escalated_dept:
            inter.escalated_dept = escalated_dept[:24]
        if intents is not None:
            inter.intents = sorted(set(str(i) for i in intents if i))
        if avg_ttfa_ms is not None:
            inter.avg_ttfa_ms = max(0, int(avg_ttfa_ms))
        if p95_ttfa_ms is not None:
            inter.p95_ttfa_ms = max(0, int(p95_ttfa_ms))
        if est_cost_inr is not None:
            inter.est_cost_inr = Decimal(str(round(max(0.0, est_cost_inr), 2)))
        await self.db.commit()

    async def list_interactions(
        self,
        *,
        language: str | None = None,
        outcome: str | None = None,
        escalated: bool | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict[str, Any]:
        stmt = select(Interaction)
        if language:
            stmt = stmt.where(Interaction.language_primary == language)
        if outcome and outcome.upper() in VALID_OUTCOMES:
            stmt = stmt.where(Interaction.outcome == outcome.upper())
        if escalated is True:
            stmt = stmt.where(Interaction.escalated_dept.is_not(None))
        elif escalated is False:
            stmt = stmt.where(Interaction.escalated_dept.is_(None))

        total = (await self.db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(desc(Interaction.started_at)).limit(max(1, min(limit, 100))).offset(max(0, offset))
            )
        ).scalars().all()

        return {
            "integration_mode": INTEGRATION_MODE,
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "items": [self._serialize_interaction(r) for r in rows],
        }

    def _serialize_interaction(self, r: Interaction) -> dict[str, Any]:
        return {
            "interaction_id": r.interaction_id,
            "started_at": _iso_utc(r.started_at),
            "ended_at": _iso_utc(r.ended_at),
            "language_primary": r.language_primary,
            "auth_outcome": r.auth_outcome,
            "cif_masked": r.cif_masked,
            "consent_granted": r.consent_granted,
            "intents": list(r.intents or []),
            "outcome": r.outcome,
            "escalated_dept": r.escalated_dept,
            "avg_ttfa_ms": r.avg_ttfa_ms,
            "p95_ttfa_ms": r.p95_ttfa_ms,
            "est_cost_inr": f"{r.est_cost_inr:.2f}" if r.est_cost_inr is not None else None,
            "tail_hash": r.tail_hash.strip() if r.tail_hash else None,
            "pii_redacted": r.pii_redacted,
        }

    async def get_interaction_timeline(self, interaction_id: str) -> dict[str, Any]:
        inter = await self.db.get(Interaction, interaction_id)
        if inter is None:
            raise ResourceNotFoundError(f"Interaction '{interaction_id}' not found.")
        rows = (
            await self.db.execute(
                select(AuditEvent).where(AuditEvent.interaction_id == interaction_id).order_by(AuditEvent.seq.asc())
            )
        ).scalars().all()
        events = [
            {
                "seq": r.seq,
                "ts": _iso_utc(r.ts),
                "event_type": r.event_type,
                "turn_id": r.turn_id,
                "actor": r.actor,
                "payload_masked": r.payload_masked,
                "latency_ms": r.latency_ms,
                "prev_hash": r.prev_hash.strip(),
                "event_hash": r.event_hash.strip(),
            }
            for r in rows
        ]
        return {
            "integration_mode": INTEGRATION_MODE,
            "interaction": self._serialize_interaction(inter),
            "events": events,
        }

    async def verify_chain(self, interaction_id: str) -> dict[str, Any]:
        timeline = await self.get_interaction_timeline(interaction_id)
        events = timeline["events"]
        result = verify_event_chain(events)
        blob = json.dumps([e.get('payload_masked') or {} for e in events], ensure_ascii=False)
        pii_check = redact_text(blob)
        return {
            "interaction_id": interaction_id,
            **result,
            "pii_redaction_verified": len(pii_check.hits) == 0,
            "verified_at": _iso_utc(dt.datetime.now(dt.UTC)),
        }

    async def export_interactions(self, fmt: str = "json", limit: int = 200) -> tuple[str, str]:
        data = await self.list_interactions(limit=limit, offset=0)
        items = data["items"]
        if fmt == "csv":
            buf = io.StringIO()
            fields = [
                "interaction_id", "started_at", "ended_at", "language_primary",
                "auth_outcome", "cif_masked", "outcome", "escalated_dept",
                "avg_ttfa_ms", "p95_ttfa_ms", "est_cost_inr", "tail_hash",
            ]
            writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(items)
            return "text/csv", buf.getvalue()
        return "application/json", json.dumps(data, indent=2, ensure_ascii=False)

    async def record_erasure_request(self, interaction_id: str, reason: str) -> dict[str, Any]:
        """Simulated DPDP erasure: clears optional CIF display field & logs append-only erasure event."""
        inter = await self.db.get(Interaction, interaction_id)
        if inter is None:
            raise ResourceNotFoundError(f"Interaction '{interaction_id}' not found.")
        inter.cif_masked = "ERASED"
        ev = await self.append_event(
            interaction_id=interaction_id,
            event_type="DPDP_ERASURE_RECORDED",
            actor="SYSTEM",
            payload_masked={"reason": reason[:160], "statutory_audit_retained": True},
            commit=True,
        )
        return {
            "integration_mode": INTEGRATION_MODE,
            "interaction_id": interaction_id,
            "status": "ERASURE_RECORDED",
            "statutory_audit_retained": True,
            "audit_event_seq": ev["seq"],
            "note": "Non-statutory identifiers cleared; append-only redacted audit chain retained per DPDP Rule 6.",
        }

    async def get_analytics_summary(self) -> dict[str, Any]:
        total_calls = int((await self.db.execute(select(func.count()).select_from(Interaction))).scalar_one())
        escalated_calls = int(
            (await self.db.execute(select(func.count()).select_from(Interaction).where(Interaction.outcome == "ESCALATED"))).scalar_one()
        )
        contained_calls = max(0, total_calls - escalated_calls)
        containment_pct = round((contained_calls / total_calls) * 100.0, 1) if total_calls else 0.0

        dept_rows = (
            await self.db.execute(
                select(Escalation.department, func.count())
                .group_by(Escalation.department)
                .order_by(desc(func.count()))
            )
        ).all()
        reason_rows = (
            await self.db.execute(
                select(Escalation.trigger_reason, func.count())
                .group_by(Escalation.trigger_reason)
                .order_by(desc(func.count()))
                .limit(10)
            )
        ).all()
        sec_blocks = int(
            (
                await self.db.execute(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(AuditEvent.event_type.in_(("SECURITY_STATE_DENIED", "SECURITY_UNKNOWN_TOOL", "IDOR_PARAM_STRIPPED", "CONFIRMATION_REJECTED")))
                )
            ).scalar_one()
        )
        lat_row = (
            await self.db.execute(
                select(
                    func.avg(Interaction.avg_ttfa_ms),
                    func.avg(Interaction.p95_ttfa_ms),
                    func.avg(Interaction.est_cost_inr),
                )
            )
        ).first()
        unresolved_rows = (
            await self.db.execute(
                text("SELECT intent, calls, unresolved FROM v_friction_unresolved_intents ORDER BY unresolved DESC, calls DESC LIMIT 10")
            )
        ).fetchall()

        return {
            "integration_mode": INTEGRATION_MODE,
            "total_calls": total_calls,
            "contained_calls": contained_calls,
            "escalated_calls": escalated_calls,
            "containment_rate_pct": containment_pct,
            "security_events_blocked": sec_blocks,
            "avg_ttfa_ms": round(float(lat_row[0]), 1) if lat_row and lat_row[0] is not None else 0.0,
            "avg_p95_ttfa_ms": round(float(lat_row[1]), 1) if lat_row and lat_row[1] is not None else 0.0,
            "avg_est_cost_inr": round(float(lat_row[2]), 2) if lat_row and lat_row[2] is not None else 0.0,
            "escalations_by_department": {str(d): int(c) for d, c in dept_rows},
            "escalations_by_reason": {str(r): int(c) for r, c in reason_rows},
            "top_unresolved_intents": [
                {"intent": str(r[0]), "calls": int(r[1]), "unresolved": int(r[2])}
                for r in unresolved_rows
            ],
        }
