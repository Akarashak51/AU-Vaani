"""Unit tests for Step 4 KB embedder, RRF fusion, language detection, and INR formatter."""
import math
import unittest

from app.dialogue.formatter import format_inr
from app.dialogue.language import detect_language
from app.kb.embedder import EMBED_DIM, embed_query, reciprocal_rank_fusion


class TestKBAndFormatter(unittest.TestCase):
    def test_mock_embedder_deterministic_and_unit_norm(self) -> None:
        v1 = embed_query("zero balance BSBDA savings account", mode="mock")
        v2 = embed_query("zero balance BSBDA savings account", mode="mock")
        self.assertEqual(len(v1), EMBED_DIM)
        self.assertEqual(v1, v2)
        norm = math.sqrt(sum(x * x for x in v1))
        self.assertAlmostEqual(norm, 1.0, places=3)

    def test_reciprocal_rank_fusion_promotes_overlap(self) -> None:
        dense = [
            {"chunk_id": "c1", "content": "A"},
            {"chunk_id": "c2", "content": "B"},
        ]
        lexical = [
            {"chunk_id": "c2", "content": "B"},
            {"chunk_id": "c3", "content": "C"},
        ]
        fused = reciprocal_rank_fusion(dense, lexical, top_k=3)
        self.assertEqual(fused[0]["chunk_id"], "c2")
        self.assertEqual(len(fused), 3)

    def test_indian_rupee_formatting(self) -> None:
        self.assertEqual(format_inr("250000"), "₹2,50,000.00")
        self.assertEqual(format_inr("12345678.5"), "₹1,23,45,678.50")
        self.assertEqual(format_inr("950"), "₹950.00")
        self.assertEqual(format_inr("-14500.25"), "-₹14,500.25")

    def test_language_detection(self) -> None:
        self.assertEqual(detect_language("What is the FD interest rate?"), "en-IN")
        self.assertEqual(detect_language("Mera Value account ka balance batao"), "hinglish")
        self.assertEqual(detect_language("मेरा बैलेंस कितना है?"), "hi-IN")


if __name__ == "__main__":
    unittest.main()
