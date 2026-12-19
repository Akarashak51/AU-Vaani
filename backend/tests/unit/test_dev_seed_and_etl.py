"""Offline unit tests validating Step 2 dev-seed generator and KB chunker/embedder."""
from pathlib import Path

from data.ingestion.generate_dev_seed import CARD_TIER_MAP, generate_dev_seed
from openpyxl import load_workbook


def test_dev_seed_matches_uc3_cardinalities(tmp_path: Path) -> None:
    paths = generate_dev_seed(tmp_path)
    wb = load_workbook(paths["excel"], read_only=True, data_only=True)
    cust_rows = list(wb["Customer_Master"].iter_rows(values_only=True))
    txn_rows = list(wb["Last_5_Transactions"].iter_rows(values_only=True))
    wb.close()

    assert len(cust_rows) - 1 == 100, "Must have exactly 100 synthetic customers"
    assert len(txn_rows) - 1 == 1742, "Must have exactly 1,742 transactions"

    valid_types = {t[0] for t in CARD_TIER_MAP}
    seen_types: set[str] = set()
    all_accts: set[str] = set()
    multi_acct_customers = 0

    for row in cust_rows[1:]:
        accts_for_cust = 0
        for col_no, col_type in ((4, 5), (7, 8), (10, 11)):
            if row[col_no]:
                accts_for_cust += 1
                all_accts.add(str(row[col_no]))
                assert row[col_type] in valid_types
                seen_types.add(row[col_type])
        assert 1 <= accts_for_cust <= 3
        if accts_for_cust >= 2:
            multi_acct_customers += 1

    assert seen_types == valid_types, "All 6 official account types must be represented"
    assert multi_acct_customers >= 50, "Must include multi-account customers for disambiguation"

    for row in txn_rows[1:]:
        assert str(row[0]) in all_accts, "Orphan transaction account detected"
        assert row[3] in {"CREDIT", "DEBIT"}
        assert float(row[4]) > 0
