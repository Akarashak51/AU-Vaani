"""Tamper-evident PostgreSQL-only audit trail, chain verifier & friction analytics (ADR-004)."""
from app.audit.handler import make_audit_hook
from app.audit.hasher import GENESIS_HASH, canonical_event_json, compute_event_hash, verify_event_chain

__all__ = [
    "GENESIS_HASH",
    "canonical_event_json",
    "compute_event_hash",
    "make_audit_hook",
    "verify_event_chain",
]
