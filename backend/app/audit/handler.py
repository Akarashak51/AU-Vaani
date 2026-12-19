"""Adapter bridging PolicyGateway audit callbacks to AuditRepository."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.security.redactor import redact_dict


def make_audit_hook(
    audit_repo: Any,
    *,
    session_to_interaction: Callable[[str], str] | None = None,
) -> Callable[[str, str, dict[str, Any]], Awaitable[None]]:
    async def _hook(session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        safe = redact_dict(payload)
        iid = str(safe.get("interaction_id") or (session_to_interaction(session_id) if session_to_interaction else ""))
        if not iid:
            return
        await audit_repo.ensure_interaction(iid)
        await audit_repo.append_event(
            interaction_id=iid,
            event_type=event_type[:48],
            actor="POLICY_GATEWAY",
            payload_masked=safe,
        )

    return _hook
