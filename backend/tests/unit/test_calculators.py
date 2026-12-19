"""Unit tests for deterministic Decimal financial calculators (LLD §8 fixtures)."""
import datetime as dt
import unittest

from app.mock_bank.calculators import (
    calculate_credit_card_metrics,
    calculate_fd_maturity,
    calculate_loan_metrics,
)


class TestFinancialCalculators(unittest.TestCase):
    def test_fd_fix_01_two_years_quarterly(self) -> None:
        res = calculate_fd_maturity("250000.00", "7.50", dt.date(2028, 12, 12), exact_quarters=8)
        self.assertEqual(res["maturity_amount_inr"], "290055.42")
        self.assertEqual(res["interest_earned_inr"], "40055.42")
        self.assertEqual(res["method"], "QUARTERLY_COMPOUND")

    def test_fd_fix_02_245_days_quarterly(self) -> None:
        res = calculate_fd_maturity(
            "250000.00", "7.50", dt.date(2027, 8, 14), reference_date=dt.date(2026, 12, 12)
        )
        self.assertEqual(res["days"], 245)
        self.assertEqual(res["maturity_amount_inr"], "262785.27")
        self.assertEqual(res["interest_earned_inr"], "12785.27")
        self.assertEqual(res["basis"], "PROJECTED_FROM_CURRENT_BALANCE_TO_MATURITY")

    def test_fd_fix_03_90_days_simple(self) -> None:
        res = calculate_fd_maturity(
            "250000.00", "5.50", dt.date(2027, 3, 12), reference_date=dt.date(2026, 12, 12)
        )
        self.assertEqual(res["days"], 90)
        self.assertEqual(res["method"], "SIMPLE_INTEREST")
        self.assertEqual(res["maturity_amount_inr"], "253390.41")
        self.assertEqual(res["interest_earned_inr"], "3390.41")

    def test_fd_already_matured(self) -> None:
        res = calculate_fd_maturity(
            "100000.00", "7.00", dt.date(2026, 12, 1), reference_date=dt.date(2026, 12, 12)
        )
        self.assertEqual(res["status"], "MATURED")
        self.assertEqual(res["interest_earned_inr"], "0.00")

    def test_credit_card_and_loan_helpers(self) -> None:
        cc = calculate_credit_card_metrics("25000", "100000")
        self.assertEqual(cc["available_credit_limit_inr"], "75000.00")
        self.assertEqual(cc["utilization_pct"], "25.0")

        ln = calculate_loan_metrics("450000", "15000", 12, 24)
        self.assertEqual(ln["total_emis"], 36)
        self.assertEqual(ln["remaining_scheduled_outflow_inr"], "360000.00")


if __name__ == "__main__":
    unittest.main()
