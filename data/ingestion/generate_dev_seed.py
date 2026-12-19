"""Temporary local development seed generator for AU Vaani (Step 2).

WARNING: Generates clearly labeled SYNTHETIC DEV-ONLY fixtures matching UC3 Section 3
cardinalities (100 customers, 1-3 savings accounts per CIF, 1,742 transactions, and all
6 official account-to-debit-card tiers) so engineering & testing can proceed while waiting
for the official HackerEarth Section 3 bundle.

MUST be purged and replaced via `python -m data.ingestion.run_all --reset` once official
approved files are placed in `data/raw/`.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path

from openpyxl import Workbook

CARD_TIER_MAP: list[tuple[str, str, str]] = [
    ("BSBDA", "RuPay Classic", "RuPay"),
    ("Vikaas", "RuPay Classic", "RuPay"),
    ("Digital", "RuPay Platinum", "RuPay"),
    ("Value", "Visa Gold", "Visa"),
    ("Platinum", "Platinum Debit Card", "TBD_OFFICIAL"),
    ("Royale", "Royale Debit Card", "TBD_OFFICIAL"),
]

FIRST_NAMES = [
    "Rohan", "Sunita", "Ananya", "Vikram", "Priya", "Amit", "Neha", "Rajesh",
    "Kavita", "Suresh", "Meera", "Deepak", "Pooja", "Arjun", "Divya", "Manish",
    "Sneha", "Nikhil", "Swati", "Karan",
]
LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Gupta", "Mehta", "Agarwal", "Joshi", "Nair",
    "Reddy", "Kulkarni", "Bansal", "Rathore", "Choudhary", "Tiwari", "Singh",
]
DESCRIPTIONS_DR = [
    "UPI/SWIGGY/ORDER", "UPI/ZOMATO/FOOD", "POS/RELIANCE FRESH", "ECOM/AMAZON PAY INDIA",
    "ATM/CASH WDL/JAIPUR", "UPI/ELECTRICITY BILL", "ECOM/FLIPKART INTERNET",
    "UPI/METRO RECHARGE", "POS/APOLLO PHARMACY", "UPI/AIRTEL PREPAID",
]
DESCRIPTIONS_CR = [
    "NEFT/SALARY CREDIT", "UPI/REFUND MERCHANT", "IMPS/TRANSFER RECEIVED",
    "INT/SAVINGS INTEREST", "UPI/CASHBACK CREDIT",
]


def generate_dev_seed(out_dir: Path, seed: int = 20261212) -> dict[str, Path]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws_cust = wb.active
    ws_cust.title = "Customer_Master"

    cust_headers = [
        "CIF_ID", "Customer_Name", "Mobile_Number", "Customer_Segment",
        "Savings_Acct_1_No", "Savings_Acct_1_Type", "Savings_Acct_1_Balance",
        "Savings_Acct_2_No", "Savings_Acct_2_Type", "Savings_Acct_2_Balance",
        "Savings_Acct_3_No", "Savings_Acct_3_Type", "Savings_Acct_3_Balance",
        "FD_Ref_Last4", "FD_Balance", "FD_Interest_Rate", "FD_Start_Date", "FD_Maturity_Date",
        "Loan_Type", "Loan_Balance", "EMI_Amount", "EMIs_Paid", "EMIs_Left", "EMI_Due_Date",
        "Debit_Card_Last4", "Debit_ECOM_Status", "Debit_POS_Status", "Debit_ATM_Status",
        "Credit_Card_Last4", "Credit_Card_Type", "Credit_Card_Outstanding",
        "Credit_Card_Limit", "Credit_Card_Bill_Date", "Credit_Card_Due_Date",
    ]
    ws_cust.append(cust_headers)

    acct_types = [t[0] for t in CARD_TIER_MAP]
    all_accounts: list[str] = []
    used_accts: set[str] = set()
    used_mobiles: set[str] = set()
    base_date = dt.date(2026, 12, 12)

    for i in range(1, 101):
        cif = f"CIF{100000 + i}"
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        while True:
            mob = f"{rng.choice([7, 8, 9])}{rng.randint(100000000, 999999999)}"
            if mob not in used_mobiles:
                used_mobiles.add(mob)
                break
        seg = "SENIOR_CITIZEN" if i % 5 == 0 else "GENERAL"

        # Guarantee strong coverage of 1, 2, and 3 savings accounts for disambiguation tests
        n_accts = 1 if i <= 30 else (2 if i <= 75 else 3)
        chosen_types = rng.sample(acct_types, k=n_accts)
        if i <= 6:
            # Guarantee every official account type appears in slot 1 of first 6 customers
            chosen_types[0] = acct_types[i - 1]

        slots: list[object] = []
        for s_idx in range(3):
            if s_idx < n_accts:
                while True:
                    acct_no = f"2601{rng.randint(1000000000, 9999999999)}"
                    if acct_no not in used_accts:
                        used_accts.add(acct_no)
                        break
                bal = round(rng.uniform(1500, 485000), 2)
                if chosen_types[s_idx] == "BSBDA" and i % 4 == 0:
                    bal = round(rng.uniform(0, 9500), 2)
                slots.extend([acct_no, chosen_types[s_idx], bal])
                all_accounts.append(acct_no)
            else:
                slots.extend([None, None, None])

        # Fixed Deposit (~70% of customers; customer 1 matches documented test fixture pattern)
        if i == 1:
            fd_vals = ["8412", 250000.00, 7.50, None, dt.date(2027, 8, 14).isoformat()]
        elif rng.random() < 0.70:
            fd_ref = f"{rng.randint(1000, 9999)}"
            fd_bal = float(rng.choice([50000, 100000, 150000, 250000, 500000, 750000]))
            fd_rate = 7.75 if seg == "SENIOR_CITIZEN" else 7.25
            mat = base_date + dt.timedelta(days=rng.randint(60, 730))
            fd_vals = [fd_ref, fd_bal, fd_rate, None, mat.isoformat()]
        else:
            fd_vals = [None, None, None, None, None]

        # Loan (~55% of customers)
        if i == 1 or rng.random() < 0.55:
            l_type = rng.choice(["HOME_LOAN", "PERSONAL_LOAN", "VEHICLE_LOAN"])
            l_bal = round(rng.uniform(85000, 2400000), 2)
            emi = round(rng.uniform(4500, 34000), 2)
            paid = rng.randint(3, 36)
            left = rng.randint(6, 48)
            due = f"{rng.choice([5, 10, 15])}th of every month"
            loan_vals = [l_type, l_bal, emi, paid, left, due]
        else:
            loan_vals = [None, None, None, None, None, None]

        # Debit card (linked to slot 1 account)
        dc_last4 = f"{rng.randint(1000, 9999)}" if i > 1 else "9104"
        dc_ecom = "ON" if (i == 1 or rng.random() < 0.8) else "OFF"
        dc_pos = "ON" if rng.random() < 0.9 else "OFF"
        dc_atm = "ON" if rng.random() < 0.9 else "OFF"

        # Credit card (~60% of customers)
        if i == 1 or rng.random() < 0.60:
            cc_last4 = f"{rng.randint(1000, 9999)}"
            cc_type = rng.choice(["LIT", "Altura", "Altura Plus", "Vetta", "Zenith"])
            cc_lim = float(rng.choice([50000, 100000, 150000, 250000, 400000]))
            cc_out = round(rng.uniform(0, cc_lim * 0.65), 2)
            cc_vals = [cc_last4, cc_type, cc_out, cc_lim, "12th of every month", "2nd of next month"]
        else:
            cc_vals = [None, None, None, None, None, None]

        ws_cust.append([cif, name, mob, seg, *slots, *fd_vals, *loan_vals, dc_last4, dc_ecom, dc_pos, dc_atm, *cc_vals])

    # Last_5_Transactions — EXACTLY 1,742 rows matching UC3 Section 3
    ws_txn = wb.create_sheet("Last_5_Transactions")
    ws_txn.append(["Account_Number", "Date", "Description", "Credit/Debit", "Amount"])
    for row_idx in range(1, 1743):
        acct = all_accounts[(row_idx - 1) % len(all_accounts)]
        t_date = base_date - dt.timedelta(days=rng.randint(1, 90))
        is_credit = rng.random() < 0.30
        t_type = "CREDIT" if is_credit else "DEBIT"
        desc = rng.choice(DESCRIPTIONS_CR if is_credit else DESCRIPTIONS_DR)
        amt = round(rng.uniform(120, 45000 if is_credit else 18500), 2)
        ws_txn.append([acct, t_date.isoformat(), desc, t_type, amt])

    # Account_Card_Mapping sheet
    ws_map = wb.create_sheet("Account_Card_Mapping")
    ws_map.append(["Account_Type", "Debit_Card_Tier", "Card_Network"])
    for row in CARD_TIER_MAP:
        ws_map.append(list(row))

    xlsx_path = out_dir / "dev_seed_dummy_data.xlsx"
    wb.save(xlsx_path)

    # Placeholder dev rates JSON (CLEARLY MARKED DEV-ONLY — replace with Rates at a Glance 23 Apr 2026)
    rates_path = out_dir / "dev_seed_rates.json"
    rates_payload = [
        {
            "product_type": "SAVINGS",
            "product_subtype": "DEV_PLACEHOLDER_STANDARD",
            "customer_segment": "GENERAL",
            "slab_min_inr": 0,
            "slab_max_inr": 100000,
            "tenure_min_days": None,
            "tenure_max_days": None,
            "rate_pct": 3.00,
            "fee_inr": None,
            "notes": "DEV-ONLY PLACEHOLDER — replace with official Rates at a Glance (23 April 2026) PDF.",
            "effective_date": "2026-04-23",
            "source_doc": "DEV_SEED_PLACEHOLDER (Replace with Rates at a Glance 23 Apr 2026)",
            "source_page": 1,
        },
        {
            "product_type": "FIXED_DEPOSIT",
            "product_subtype": "DEV_PLACEHOLDER_CALLABLE",
            "customer_segment": "GENERAL",
            "slab_min_inr": 1000,
            "slab_max_inr": 29999999,
            "tenure_min_days": 366,
            "tenure_max_days": 730,
            "rate_pct": 7.25,
            "fee_inr": None,
            "notes": "DEV-ONLY PLACEHOLDER — replace with official Rates at a Glance (23 April 2026) PDF.",
            "effective_date": "2026-04-23",
            "source_doc": "DEV_SEED_PLACEHOLDER (Replace with Rates at a Glance 23 Apr 2026)",
            "source_page": 2,
        },
        {
            "product_type": "FIXED_DEPOSIT",
            "product_subtype": "DEV_PLACEHOLDER_CALLABLE",
            "customer_segment": "SENIOR_CITIZEN",
            "slab_min_inr": 1000,
            "slab_max_inr": 29999999,
            "tenure_min_days": 366,
            "tenure_max_days": 730,
            "rate_pct": 7.75,
            "fee_inr": None,
            "notes": "DEV-ONLY PLACEHOLDER — replace with official Rates at a Glance (23 April 2026) PDF.",
            "effective_date": "2026-04-23",
            "source_doc": "DEV_SEED_PLACEHOLDER (Replace with Rates at a Glance 23 Apr 2026)",
            "source_page": 2,
        },
    ]
    rates_path.write_text(json.dumps(rates_payload, indent=2), encoding="utf-8")

    # Minimal dev KB stubs
    kb_dir = out_dir / "dev_seed_kb"
    kb_dir.mkdir(exist_ok=True)
    stubs = {
        "CASA_TD_KB_DEV.md": (
            "# CASA and Term Deposits KB (DEV PLACEHOLDER)\n\n"
            "## Zero-Balance Account (BSBDA)\n"
            "Basic Savings Bank Deposit Account (BSBDA) is a zero-balance savings account "
            "mapped to the RuPay Classic debit card. Replace this stub with the official CASA + TD KB.\n\n"
            "## Term Deposits (Fixed Deposit)\n"
            "Fixed deposits offer fixed interest for chosen tenures. Actual rates depend on tenure, "
            "deposit slab, and customer segment. TDS and premature withdrawal rules apply.\n"
        ),
        "ASSETS_KB_DEV.md": (
            "# Assets & Loans KB (DEV PLACEHOLDER)\n\n"
            "## Retail Loans Overview\n"
            "Home, vehicle, and personal loan terms, interest rates, and eligibility depend on the "
            "applicant's credit profile, income, and bank underwriting policy. Replace with official Assets KB.\n"
        ),
        "MF_INS_3IN1_KB_DEV.md": (
            "# Mutual Funds, Health Insurance, Life Insurance & 3-in-1 KB (DEV PLACEHOLDER)\n\n"
            "## Third-Party Products Disclaimer\n"
            "Mutual fund investments are subject to market risks. Insurance is the subject matter of "
            "solicitation. Replace this stub with the official MF, HI, LI and 3-in-1 KB.\n"
        ),
    }
    for fname, body in stubs.items():
        (kb_dir / fname).write_text(body, encoding="utf-8")

    return {"excel": xlsx_path, "rates": rates_path, "kb_dir": kb_dir}


if __name__ == "__main__":
    paths = generate_dev_seed(Path("data/processed/dev_seed"))
    print("Generated temporary dev-only seed:", {k: str(v) for k, v in paths.items()})
