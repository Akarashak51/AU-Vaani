"""Unit tests verifying data/processed/rates_2026_04_23.json parsed from the official PDF."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

RATES_PATH = Path(__file__).resolve().parents[3] / "data" / "processed" / "rates_2026_04_23.json"


class TestOfficialRatesJSON(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = json.loads(RATES_PATH.read_text(encoding="utf-8"))

    def test_row_count_pages_and_metadata(self) -> None:
        self.assertEqual(len(self.rows), 199)
        pages = {r["source_page"] for r in self.rows}
        self.assertEqual(pages, {1, 2, 3, 4, 5, 6, 7})
        for r in self.rows:
            self.assertEqual(r["effective_date"], "2026-04-23")
            self.assertFalse(r["source_doc"].upper().startswith("DEV"))
            self.assertIn(r["customer_segment"], {"GENERAL", "SENIOR_CITIZEN"})
            self.assertTrue(r["product_type"] and r["product_subtype"])

    def _find(self, ptype: str, substr: str, seg: str = "GENERAL") -> dict:
        matches = [
            r for r in self.rows
            if r["product_type"] == ptype and substr.lower() in r["product_subtype"].lower() and r["customer_segment"] == seg
        ]
        self.assertTrue(matches, f"Missing rate row: {ptype} / {substr} / {seg}")
        return matches[0]

    def test_key_official_rates_parity(self) -> None:
        # Page 1: Domestic Savings incremental slabs
        self.assertEqual(self._find("SAVINGS", "Less than INR 1 Lakh")["rate_pct"], 2.50)
        self.assertEqual(self._find("SAVINGS", "3 Lakhs to < 5 Lakhs")["rate_pct"], 2.75)
        self.assertEqual(self._find("SAVINGS", "5 Lakhs to < 10 Lakhs")["rate_pct"], 3.50)
        self.assertEqual(self._find("SAVINGS", "10 Lakhs to < 25 Crores")["rate_pct"], 6.50)
        self.assertEqual(self._find("SAVINGS", "25 Crores to < 100 Crores")["rate_pct"], 6.75)

        # Page 2: Peak Retail Fixed Deposit (30M 1D to 36M) & 12M 1D to 15M
        self.assertEqual(self._find("FIXED_DEPOSIT", "Callable FD (30M 1D to 36M)", "GENERAL")["rate_pct"], 7.25)
        self.assertEqual(self._find("FIXED_DEPOSIT", "Callable FD (30M 1D to 36M)", "SENIOR_CITIZEN")["rate_pct"], 7.75)
        self.assertEqual(self._find("FIXED_DEPOSIT", "Non-Callable FD (30M 1D to 36M)", "GENERAL")["rate_pct"], 7.35)
        self.assertEqual(self._find("FIXED_DEPOSIT", "Callable FD (12M 1D to 15M)", "GENERAL")["rate_pct"], 7.10)
        self.assertEqual(self._find("FIXED_DEPOSIT", "Callable FD (12M 1D to 15M)", "SENIOR_CITIZEN")["rate_pct"], 7.60)

        # Page 5: Credit Cards
        self.assertEqual(self._find("CREDIT_CARD", "Zenith+ Card")["fee_inr"], 4999)
        self.assertEqual(self._find("CREDIT_CARD", "LIT Card")["fee_inr"], 0)
        self.assertEqual(self._find("CREDIT_CARD_CHARGE", "Revolving Credit: Zenith+")["rate_pct"], 23.88)

        # Page 6: Debit Cards
        self.assertEqual(self._find("DEBIT_CARD_FEE", "AU Royale Debit Card")["fee_inr"], 1399)
        self.assertEqual(self._find("DEBIT_CARD_FEE", "AU RuPay Classic Debit Card")["fee_inr"], 349)

        # Page 7: Remittance Fees
        self.assertEqual(self._find("REMITTANCE_FEE", "NEFT Outward (Above 1 Lakh)")["fee_inr"], 10)
        self.assertEqual(self._find("REMITTANCE_FEE", "IMPS Outward (Above 1,00,000)")["fee_inr"], 15)
        self.assertEqual(self._find("REMITTANCE_FEE", "RTGS Outward")["fee_inr"], 10)


if __name__ == "__main__":
    unittest.main()
