"""Canonical SHA-256 hash-chain utilities matching docs/05_DATA_DICTIONARY.md & migration 0002."""
from __future__ import annotations

import hashlib
import json
from typing import Any

GENESIS_HASH = "0" * 64


def canonical_event_json(
    *,
    seq: int,
    ts_iso: str,
    event_type: str,
    actor: str,
    payload_masked: dict[str, Any],
) -> str:
    record = {
        "seq": int(seq),
        "ts": ts_iso,
        "event_type": event_type,
        "actor": actor,
        "payload_masked": payload_masked,
    }
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_event_hash(
    prev_hash: str,
    *,
    seq: int,
    ts_iso: str,
    event_type: str,
    actor: str,
    payload_masked: dict[str, Any],
) -> str:
    canonical = canonical_event_json(
        seq=seq,
        ts_iso=ts_iso,
        event_type=event_type,
        actor=actor,
        payload_masked=payload_masked,
    )
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


def verify_event_chain(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify contiguous seq starting at 0, genesis prev_hash, link equality, and SHA-256 digests."""
    if not events:
        return {
            "events_checked": 0,
            "chain_valid": True,
            "genesis_hash": GENESIS_HASH,
            "tail_hash": None,
            "broken_at_seq": None,
            "reason": None,
        }

    expected_prev = GENESIS_HASH
    tail_hash = GENESIS_HASH
    for expected_seq, ev in enumerate(events):
        seq = int(ev["seq"])
        prev_hash = str(ev["prev_hash"]).strip()
        event_hash = str(ev["event_hash"]).strip()
        if seq != expected_seq:
            return {
                "events_checked": expected_seq + 1,
                "chain_valid": False,
                "genesis_hash": GENESIS_HASH,
                "tail_hash": tail_hash,
                "broken_at_seq": seq,
                "reason": f"Sequence gap: expected {expected_seq}, got {seq}",
            }
        if prev_hash != expected_prev:
            return {
                "events_checked": expected_seq + 1,
                "chain_valid": False,
                "genesis_hash": GENESIS_HASH,
                "tail_hash": tail_hash,
                "broken_at_seq": seq,
                "reason": "prev_hash mismatch",
            }
        recomputed = compute_event_hash(
            prev_hash,
            seq=seq,
            ts_iso=str(ev["ts"]),
            event_type=str(ev["event_type"]),
            actor=str(ev["actor"]),
            payload_masked=dict(ev.get("payload_masked") or {}),
        )
        if recomputed != event_hash:
            return {
                "events_checked": expected_seq + 1,
                "chain_valid": False,
                "genesis_hash": GENESIS_HASH,
                "tail_hash": tail_hash,
                "broken_at_seq": seq,
                "reason": "event_hash digest mismatch (tampering detected)",
            }
        expected_prev = event_hash
        tail_hash = event_hash

    return {
        "events_checked": len(events),
        "chain_valid": True,
        "genesis_hash": GENESIS_HASH,
        "tail_hash": tail_hash,
        "broken_at_seq": None,
        "reason": None,
    }
