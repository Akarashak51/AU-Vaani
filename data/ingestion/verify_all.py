"""Runs the blocking ETL reconciliation checks defined in docs/05_DATA_DICTIONARY.md."""
from __future__ import annotations

import os
import sys

import psycopg


def run_checks() -> int:
    dsn = os.getenv("DATABASE_URL", "postgresql://auv:auv_local_pass@localhost:5432/au_vaani")
    dsn = dsn.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")

    failures = 0
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        def check(cid: str, label: str, ok: bool, detail: str) -> None:
            nonlocal failures
            status = "PASS" if ok else "FAIL"
            print(f"[{status}] {cid}: {label} ({detail})")
            if not ok:
                failures += 1

        cur.execute("SELECT COUNT(*) FROM customers;")
        n_cust = cur.fetchone()[0]
        check("ETL-01", "Customer count equals 100", n_cust == 100, f"actual={n_cust}")

        cur.execute("SELECT COUNT(*) FROM (SELECT cif_id, COUNT(*) c FROM savings_accounts GROUP BY cif_id HAVING COUNT(*) > 3) t;")
        over_3 = cur.fetchone()[0]
        check("ETL-02", "Every customer has <= 3 savings accounts", over_3 == 0, f"violations={over_3}")

        cur.execute("SELECT COUNT(*) FROM transactions;")
        n_txn = cur.fetchone()[0]
        check("ETL-03", "Transaction count equals 1,742", n_txn == 1742, f"actual={n_txn}")

        cur.execute("SELECT COUNT(*) FROM savings_accounts sa LEFT JOIN card_tier_mappings m ON sa.account_type = m.account_type WHERE m.account_type IS NULL;")
        bad_types = cur.fetchone()[0]
        check("ETL-04", "All savings account_types map to card_tier_mappings", bad_types == 0, f"unmapped={bad_types}")

        cur.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM savings_accounts WHERE balance_inr < 0) + "
            "(SELECT COUNT(*) FROM loans WHERE emis_paid < 0 OR emis_left < 0) + "
            "(SELECT COUNT(*) FROM transactions WHERE txn_type NOT IN ('CREDIT', 'DEBIT') OR amount_inr < 0);"
        )
        neg = cur.fetchone()[0]
        check("ETL-05", "Zero negative balances/EMIs or invalid txn_type", neg == 0, f"violations={neg}")

        cur.execute(
            "SELECT COUNT(*) FROM debit_cards dc "
            "JOIN savings_accounts sa ON dc.account_id = sa.account_id "
            "JOIN card_tier_mappings m ON sa.account_type = m.account_type "
            "WHERE dc.card_tier <> m.debit_card_tier;"
        )
        bad_tiers = cur.fetchone()[0]
        check("ETL-06", "Debit card tiers match mapped savings account type", bad_tiers == 0, f"mismatches={bad_tiers}")

        cur.execute("SELECT COUNT(*) FROM official_rates;")
        n_rates = cur.fetchone()[0]
        check("ETL-07", "official_rates populated (manual PDF parity required)", n_rates > 0, f"rows={n_rates}")

        cur.execute("SELECT COUNT(*) FROM kb_chunks WHERE content = '' OR embedding IS NULL OR page_number IS NULL OR page_number <= 0;")
        bad_kb = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM kb_chunks;")
        n_kb = cur.fetchone()[0]
        check("ETL-08", "kb_chunks populated with non-null embeddings & page numbers", n_kb > 0 and bad_kb == 0, f"total={n_kb}, invalid={bad_kb}")

    print(f"\nSummary: {8 - failures}/8 automated DB checks passed (ETL-09: re-run run_all without --reset and verify again — counts must not change).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run_checks())
