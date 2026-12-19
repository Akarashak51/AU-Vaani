"""Unit test verifying benchmarks/scenarios.json structure and UC3 coverage."""
from __future__ import annotations

import json
import unittest
from collections import Counter
from pathlib import Path

SCENARIOS_PATH = Path(__file__).resolve().parents[3] / "benchmarks" / "scenarios.json"


class TestBenchmarkSuiteSchema(unittest.TestCase):
    def test_thirty_balanced_scenarios_and_official_sources(self) -> None:
        data = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        scenarios = data["scenarios"]
        self.assertEqual(len(scenarios), 30)
        self.assertEqual(dict(Counter(s["language"] for s in scenarios)), {"en-IN": 10, "hi-IN": 10, "hinglish": 10})
        self.assertEqual(
            dict(Counter(s["category"] for s in scenarios)),
            {
                "KB_PRODUCT": 6,
                "OFFICIAL_RATES": 5,
                "PERSONAL_DISAMBIG": 6,
                "MULTI_TURN_ANAPHORA": 4,
                "CARD_ACTIONS": 5,
                "ESCALATION_FALLBACK": 4,
            },
        )
        recs = [r["id"] for r in data["official_sources"]["sample_recordings"]]
        self.assertEqual(recs, ["Rec1", "Rec2_Eng", "Rec3_Eng_Hin"])


if __name__ == "__main__":
    unittest.main()
