"""Adapter bridging PolicyGateway escalation calls to EscalationRepository + SupervisorHub."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.escalation.hub import SupervisorHub, supervisor_hub
from app.escalation.packet import build_handoff_packet


def make_escalation_handler(
    esc_repo: Any,
    *,
    hub: SupervisorHub = supervisor_hub,
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    async def _handle(raw_packet: dict[str, Any]) -> dict[str, Any]:
        packet = build_handoff_packet(
            interaction_id=str(raw_packet["interaction_id"]),
            department=str(raw_packet.get("department") or "CASA_OPS"),
            reason=str(raw_packet.get("reason") or "CUSTOMER_REQUEST"),
            auth_status=str(raw_packet.get("auth_status") or "UNVERIFIED"),
            cif_id=raw_packet.get("cif_masked"),
            preferred_language=str(raw_packet.get("preferred_language") or "hinglish"),
            sentiment=str(raw_packet.get("sentiment") or "NEUTRAL"),
            actions_completed=raw_packet.get("actions_completed"),
        )
        saved = await esc_repo.create_escalation(packet)
        await hub.broadcast("escalation.new", saved)
        return saved

    return _handle
