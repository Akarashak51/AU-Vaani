"""Deterministic financial calculators using Python Decimal (NFR-12, LLD §8).

Never delegate banking arithmetic to an LLM.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

TWO_DP = Decimal("0.01")
ONE_DP = Decimal("0.1")
FD_DISCLAIMER = (
    "Approximate maturity value assuming standard compounding; "
    "TDS and premature withdrawal rules apply as per bank policy."
)


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def calculate_fd_maturity(
    principal_inr: Decimal | str | float,
    annual_rate_pct: Decimal | str | float,
    maturity_date: dt.date,
    start_date: dt.date | None = None,
    reference_date: dt.date | None = None,
    exact_quarters: int | None = None,
) -> dict[str, Any]:
    """Compute FD maturity payout deterministically.

    - Standard FD (days > 180): quarterly compounding n = 4, A = P * (1 + r/4)^(4 * d / 365)
    - Short-term FD (days <= 180): simple interest, A = P * (1 + r * d / 365)
    - If maturity_date <= base_date: returns status MATURED with 0 projected interest.
    """
    p = Decimal(str(principal_inr))
    r = Decimal(str(annual_rate_pct)) / Decimal(100)
    ref = reference_date or dt.date.today()

    if start_date is not None:
        base_date = start_date
        basis = "FROM_BOOKING_DATE_TO_MATURITY"
    else:
        base_date = ref
        basis = "PROJECTED_FROM_CURRENT_BALANCE_TO_MATURITY"

    if exact_quarters is not None:
        days = round(exact_quarters * 365 / 4)
        factor = (Decimal(1) + r / Decimal(4)) ** exact_quarters
        maturity = _q2(p * factor)
        interest = _q2(maturity - p)
        return {
            "status": "ACTIVE",
            "basis": basis,
            "method": "QUARTERLY_COMPOUND",
            "principal_inr": f"{_q2(p):.2f}",
            "annual_rate_pct": f"{_q2(Decimal(str(annual_rate_pct))):.2f}",
            "quarters": exact_quarters,
            "days": days,
            "maturity_date": maturity_date.isoformat(),
            "maturity_amount_inr": f"{maturity:.2f}",
            "interest_earned_inr": f"{interest:.2f}",
            "disclaimer": FD_DISCLAIMER,
        }

    days = (maturity_date - base_date).days
    if days <= 0:
        return {
            "status": "MATURED",
            "basis": basis,
            "method": "NONE",
            "principal_inr": f"{_q2(p):.2f}",
            "annual_rate_pct": f"{_q2(Decimal(str(annual_rate_pct))):.2f}",
            "days": 0,
            "maturity_date": maturity_date.isoformat(),
            "maturity_amount_inr": f"{_q2(p):.2f}",
            "interest_earned_inr": "0.00",
            "disclaimer": "This fixed deposit has already reached maturity.",
        }

    t = Decimal(days) / Decimal(365)
    if days > 180:
        exponent = Decimal(4) * t
        base = Decimal(1) + (r / Decimal(4))
        # High-precision Decimal exp/ln for fractional exponents
        factor = (base.ln() * exponent).exp()
        method = "QUARTERLY_COMPOUND"
    else:
        factor = Decimal(1) + (r * t)
        method = "SIMPLE_INTEREST"

    maturity = _q2(p * factor)
    interest = _q2(maturity - p)
    return {
        "status": "ACTIVE",
        "basis": basis,
        "method": method,
        "principal_inr": f"{_q2(p):.2f}",
        "annual_rate_pct": f"{_q2(Decimal(str(annual_rate_pct))):.2f}",
        "days": days,
        "maturity_date": maturity_date.isoformat(),
        "maturity_amount_inr": f"{maturity:.2f}",
        "interest_earned_inr": f"{interest:.2f}",
        "disclaimer": FD_DISCLAIMER,
    }


def calculate_credit_card_metrics(
    outstanding_inr: Decimal | str | float,
    credit_limit_inr: Decimal | str | float,
) -> dict[str, str]:
    out = Decimal(str(outstanding_inr))
    lim = Decimal(str(credit_limit_inr))
    avail = max(Decimal("0.00"), lim - out)
    if lim > 0:
        util = ((out / lim) * Decimal(100)).quantize(ONE_DP, rounding=ROUND_HALF_UP)
    else:
        util = Decimal("0.0")
    return {
        "outstanding_inr": f"{_q2(out):.2f}",
        "credit_limit_inr": f"{_q2(lim):.2f}",
        "available_credit_limit_inr": f"{_q2(avail):.2f}",
        "utilization_pct": f"{util:.1f}",
    }


def calculate_loan_metrics(
    outstanding_balance_inr: Decimal | str | float,
    emi_amount_inr: Decimal | str | float,
    emis_paid: int,
    emis_left: int,
) -> dict[str, Any]:
    bal = _q2(Decimal(str(outstanding_balance_inr)))
    emi = _q2(Decimal(str(emi_amount_inr)))
    remaining_outflow = _q2(emi * Decimal(emis_left))
    return {
        "outstanding_balance_inr": f"{bal:.2f}",
        "emi_amount_inr": f"{emi:.2f}",
        "emis_paid": int(emis_paid),
        "emis_left": int(emis_left),
        "total_emis": int(emis_paid) + int(emis_left),
        "remaining_scheduled_outflow_inr": f"{remaining_outflow:.2f}",
        "note": "Remaining scheduled outflow includes future interest; distinct from principal outstanding balance.",
    }
