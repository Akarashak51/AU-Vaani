"""Warm human escalation packet builder, PostgreSQL queue & live Supervisor WS hub."""
from app.escalation.handler import make_escalation_handler
from app.escalation.hub import SupervisorHub, supervisor_hub
from app.escalation.packet import VALID_DEPARTMENTS, build_handoff_packet

__all__ = [
    "SupervisorHub",
    "VALID_DEPARTMENTS",
    "build_handoff_packet",
    "make_escalation_handler",
    "supervisor_hub",
]
