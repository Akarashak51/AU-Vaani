"""Offline unit & async tests for Step 6 audit hash-chain, escalation packets & supervisor hub."""
from __future__ import annotations

import unittest
from typing import Any

from app.audit.handler import make_audit_hook
from app.audit.hasher import GENESIS_HASH, compute_event_hash, verify_event_chain
from app.escalation.handler import make_escalation_handler
from app.escalation.hub import SupervisorHub
from app.escalation.packet import build_handoff_packet


class _FakeWS:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.messages: list[dict[str, Any]] = []

    async def send_json(self, msg: dict[str, Any]) -> None:
        if self.fail:
            raise ConnectionError("socket closed")
        self.messages.append(msg)


class TestAuditHasherAndEscalationPacket(unittest.TestCase):
    def _build_chain(self, n: int = 3) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        prev = GENESIS_HASH
        for seq in range(n):
            ts = f"2026-12-14T04:00:0{seq}Z"
            payload = {"turn": seq, "tool": "get_balance", "acct": "XXXX4821"}
            h = compute_event_hash(prev, seq=seq, ts_iso=ts, event_type="TOOL_EXECUTED", actor="POLICY_GATEWAY", payload_masked=payload)
            events.append({"seq": seq, "ts": ts, "event_type": "TOOL_EXECUTED", "actor": "POLICY_GATEWAY", "payload_masked": payload, "prev_hash": prev, "event_hash": h})
            prev = h
        return events

    def test_valid_chain_passes_verification(self) -> None:
        chain = self._build_chain(4)
        res = verify_event_chain(chain)
        self.assertTrue(res["chain_valid"])
        self.assertEqual(res["events_checked"], 4)
        self.assertEqual(res["tail_hash"], chain[-1]["event_hash"])

    def test_one_byte_tamper_fails_verification(self) -> None:
        chain = self._build_chain(3)
        chain[1]["payload_masked"]["acct"] = "XXXX9999"
        res = verify_event_chain(chain)
        self.assertFalse(res["chain_valid"])
        self.assertEqual(res["broken_at_seq"], 1)

    def test_sequence_gap_and_bad_genesis_rejected(self) -> None:
        chain = self._build_chain(2)
        chain[1]["seq"] = 5
        self.assertFalse(verify_event_chain(chain)["chain_valid"])

        bad_gen = self._build_chain(1)
        bad_gen[0]["prev_hash"] = "f" * 64
        self.assertFalse(verify_event_chain(bad_gen)["chain_valid"])

    def test_handoff_packet_masks_pii_and_sets_priority(self) -> None:
        pkt = build_handoff_packet(
            interaction_id="AUV-20261214-10001",
            department="cards_and_fraud",
            reason="unauthorized_transaction_dispute",
            auth_status="AUTH_VERIFIED",
            cif_id="CIF100001",
            customer_name="Anjali Sharma",
            preferred_language="hinglish",
            sentiment="FRUSTRATED",
            actions_completed=[{"action": "DISABLE_ECOM", "receipt_id": "AUV-TXN-123456"}],
        )
        self.assertEqual(pkt["department"], "CARDS_AND_FRAUD")
        self.assertEqual(pkt["priority"], "HIGH")
        self.assertEqual(pkt["cif_masked"], "CIF***001")
        self.assertEqual(pkt["customer_masked_name"], "A. Sharma")
        self.assertEqual(len(pkt["summary_bullets"]), 3)
        self.assertIn("AUV-TXN-123456", pkt["summary_bullets"][1])
        self.assertEqual(pkt["integration_mode"], "SIMULATED_MOCK_BANK")


class TestSupervisorHubAndHooks(unittest.IsolatedAsyncioTestCase):
    async def test_hub_broadcasts_and_prunes_dead_sockets(self) -> None:
        hub = SupervisorHub()
        good = _FakeWS()
        dead = _FakeWS(fail=True)
        await hub.connect(good)
        await hub.connect(dead)
        self.assertEqual(hub.connection_count, 2)

        delivered = await hub.broadcast("escalation.new", {"interaction_id": "AUV-20261214-10001"})
        self.assertEqual(delivered, 1)
        self.assertEqual(hub.connection_count, 1)
        self.assertEqual(good.messages[0]["type"], "escalation.new")

    async def test_audit_hook_and_escalation_handler(self) -> None:
        recorded: list[dict[str, Any]] = []

        class _FakeAuditRepo:
            async def ensure_interaction(self, iid: str) -> None:
                pass

            async def append_event(self, **kwargs: Any) -> None:
                recorded.append(kwargs)

        hook = make_audit_hook(_FakeAuditRepo(), session_to_interaction=lambda _s: "AUV-20261214-10002")
        await hook("sess_1", "TOOL_EXECUTED", {"mobile": "9876543210", "tool": "get_balance"})
        self.assertEqual(recorded[0]["payload_masked"]["mobile"], "XXXXXX3210")

        hub = SupervisorHub()
        ws = _FakeWS()
        await hub.connect(ws)

        class _FakeEscRepo:
            async def create_escalation(self, pkt: dict[str, Any]) -> dict[str, Any]:
                return {**pkt, "escalation_id": 7, "status": "OPEN"}

        esc_handler = make_escalation_handler(_FakeEscRepo(), hub=hub)
        saved = await esc_handler({"interaction_id": "AUV-20261214-10002", "department": "LOANS_AND_EMI", "reason": "LOAN_RESTRUCTURING"})
        self.assertEqual(saved["escalation_id"], 7)
        self.assertEqual(len(ws.messages), 1)


if __name__ == "__main__":
    unittest.main()
