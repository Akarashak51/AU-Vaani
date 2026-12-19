"""Idempotent ETL loader for UC3 Inbound Voice Agent Dummy Data Excel workbook."""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg
import yaml
from openpyxl import load_workbook

OFFICIAL_CARD_TIERS: list[tuple[str, str, str | None]] = [
    ("BSBDA", "RuPay Classic", "RuPay"),
    ("Vikaas", "RuPay Classic", "RuPay"),
    ("Digital", "RuPay Platinum", "RuPay"),
    ("Value", "Visa Gold", "Visa"),
    ("Platinum", "Platinum Debit Card", None),
    ("Royale", "Royale Debit Card", None),
]
TIER_BY_TYPE = {acct: tier for acct, tier, _ in OFFICIAL_CARD_TIERS}


def _norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(label or "").strip().lower())


def _find_sheet(wb, aliases: list[str]):
    by_norm = {_norm(name): name for name in wb.sheetnames}
    for alias in aliases:
        if _norm(alias) in by_norm:
            return wb[by_norm[_norm(alias)]]
    raise ValueError(f"None of sheet aliases {aliases} found in workbook sheets {wb.sheetnames}")


def _header_index(header_row: tuple[Any, ...]) -> dict[str, int]:
    return {_norm(val): idx for idx, val in enumerate(header_row) if val is not None}


def _pick(row: tuple[Any, ...], hidx: dict[str, int], aliases: list[str]) -> Any:
    for alias in aliases:
        pos = hidx.get(_norm(alias))
        if pos is not None and pos < len(row):
            val = row[pos]
            if val is not None and str(val).strip() != "":
                return val
    return None


def _to_decimal(val: Any, default: Decimal | None = None) -> Decimal | None:
    if val is None:
        return default
    cleaned = re.sub(r"[,₹%\s]", "", str(val).strip())
    if not cleaned:
        return default
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return default


def _to_bool(val: Any, default: bool = True) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in {"1", "true", "yes", "y", "on", "enabled", "active"}:
        return True
    if s in {"0", "false", "no", "n", "off", "disabled", "inactive"}:
        return False
    return default


def _to_date(val: Any) -> dt.date | None:
    if val is None:
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s[:11] if "%b" in fmt else s[:20], fmt).date()
        except ValueError:
            continue
    return None




def _format_date_str(val: Any) -> str | None:
    """Format Excel datetime/date/string dates cleanly as YYYY-MM-DD (or raw string if descriptive)."""
    if val is None:
        return None
    parsed = _to_date(val)
    if parsed is not None:
        return parsed.isoformat()
    s = str(val).strip()
    return s[:32] if s else None


def _hash_account(acct_raw: str, pepper: str) -> tuple[str, str]:
    digits = re.sub(r"\s+", "", str(acct_raw).strip())
    digest = hashlib.sha256(f"{digits}:{pepper}".encode()).hexdigest()
    return digest, digits[-4:].zfill(4)


def _norm_mobile(mob_raw: Any) -> tuple[str, str]:
    digits = re.sub(r"\D", "", str(mob_raw or ""))
    if len(digits) > 10:
        digits = digits[-10:]
    if len(digits) != 10:
        raise ValueError(f"Invalid mobile number value during ETL: {mob_raw!r}")
    return digits, digits[-4:]


def ingest_mock_bank(
    excel_path: Path,
    column_map_path: Path,
    sync_db_url: str,
    pepper: str,
    reset: bool = False,
) -> dict[str, int]:
    cmap = yaml.safe_load(column_map_path.read_text(encoding="utf-8"))
    wb = load_workbook(excel_path, read_only=True, data_only=True)
    ws_cust = _find_sheet(wb, cmap["sheets"]["customer_master"])
    ws_txn = _find_sheet(wb, cmap["sheets"]["transactions"])

    cm = cmap["customer_master"]
    tm = cmap["transactions"]

    dsn = sync_db_url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    counts = {"customers": 0, "savings_accounts": 0, "debit_cards": 0, "credit_cards": 0, "fixed_deposits": 0, "loans": 0, "transactions": 0}

    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            if reset:
                cur.execute(
                    "TRUNCATE TABLE action_receipts, transactions, loans, fixed_deposits, "
                    "credit_cards, debit_cards, savings_accounts, customers RESTART IDENTITY CASCADE;"
                )

            for acct_type, card_tier, network in OFFICIAL_CARD_TIERS:
                cur.execute(
                    """
                    INSERT INTO card_tier_mappings (account_type, debit_card_tier, card_network)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (account_type) DO UPDATE
                    SET debit_card_tier = EXCLUDED.debit_card_tier,
                        card_network = COALESCE(EXCLUDED.card_network, card_tier_mappings.card_network);
                    """,
                    (acct_type, card_tier, network),
                )

            acct_hash_to_uuid: dict[str, str] = {}
            cust_rows = iter(ws_cust.iter_rows(values_only=True))
            cust_hidx = _header_index(next(cust_rows))

            for row in cust_rows:
                cif = _pick(row, cust_hidx, cm["cif_id"])
                if not cif:
                    continue
                cif_str = str(cif).strip()
                full_name = str(_pick(row, cust_hidx, cm["full_name"]) or "Unknown").strip()
                mob_norm, mob_last4 = _norm_mobile(_pick(row, cust_hidx, cm["mobile"]))
                seg_raw = str(_pick(row, cust_hidx, cm["customer_segment"]) or "GENERAL").strip().upper()
                seg = "SENIOR_CITIZEN" if "SENIOR" in seg_raw else "GENERAL"

                cur.execute(
                    """
                    INSERT INTO customers (cif_id, full_name, mobile_normalized, mobile_last4, customer_segment)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (cif_id) DO UPDATE
                    SET full_name = EXCLUDED.full_name,
                        mobile_normalized = EXCLUDED.mobile_normalized,
                        mobile_last4 = EXCLUDED.mobile_last4,
                        customer_segment = EXCLUDED.customer_segment;
                    """,
                    (cif_str, full_name, mob_norm, mob_last4, seg),
                )
                counts["customers"] += 1

                primary_acct_id: str | None = None
                primary_acct_type: str | None = None
                for slot_no, slot_cfg in enumerate(cm["savings_slots"], start=1):
                    acct_no = _pick(row, cust_hidx, slot_cfg["number"])
                    if not acct_no:
                        continue
                    acct_hash, acct_last4 = _hash_account(str(acct_no), pepper)
                    raw_type = str(_pick(row, cust_hidx, slot_cfg["type"]) or "Value").strip()
                    matched_type = next((k for k in TIER_BY_TYPE if k.lower() == raw_type.lower()), raw_type)
                    bal = _to_decimal(_pick(row, cust_hidx, slot_cfg["balance"]), Decimal("0.00"))
                    cur.execute(
                        """
                        INSERT INTO savings_accounts
                            (cif_id, account_slot_no, account_number_hash, account_last4, account_type, balance_inr)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (cif_id, account_slot_no) DO UPDATE
                        SET account_type = EXCLUDED.account_type, balance_inr = EXCLUDED.balance_inr
                        RETURNING account_id;
                        """,
                        (cif_str, slot_no, acct_hash, acct_last4, matched_type, bal),
                    )
                    acct_uuid = str(cur.fetchone()[0])
                    acct_hash_to_uuid[acct_hash] = acct_uuid
                    counts["savings_accounts"] += 1
                    if primary_acct_id is None:
                        primary_acct_id, primary_acct_type = acct_uuid, matched_type

                dc_last4 = _pick(row, cust_hidx, cm["debit_card_last4"])
                if dc_last4:
                    dc_digits = re.sub(r"\D", "", str(dc_last4))[-4:].zfill(4)
                    tier = TIER_BY_TYPE.get(primary_acct_type or "", "RuPay Classic")
                    cur.execute(
                        """
                        INSERT INTO debit_cards (cif_id, account_id, card_last4, card_tier, ecom_enabled, pos_enabled, atm_enabled)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (cif_id, card_last4) DO UPDATE
                        SET card_tier = EXCLUDED.card_tier,
                            ecom_enabled = EXCLUDED.ecom_enabled,
                            pos_enabled = EXCLUDED.pos_enabled,
                            atm_enabled = EXCLUDED.atm_enabled;
                        """,
                        (
                            cif_str,
                            primary_acct_id,
                            dc_digits,
                            tier,
                            _to_bool(_pick(row, cust_hidx, cm["debit_ecom"]), True),
                            _to_bool(_pick(row, cust_hidx, cm["debit_pos"]), True),
                            _to_bool(_pick(row, cust_hidx, cm["debit_atm"]), True),
                        ),
                    )
                    counts["debit_cards"] += 1

                cc_last4 = _pick(row, cust_hidx, cm["cc_last4"])
                if cc_last4:
                    cc_digits = re.sub(r"\D", "", str(cc_last4))[-4:].zfill(4)
                    cur.execute(
                        """
                        INSERT INTO credit_cards (cif_id, card_last4, card_type, outstanding_inr, credit_limit_inr, bill_date, due_date)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (cif_id, card_last4) DO UPDATE
                        SET outstanding_inr = EXCLUDED.outstanding_inr, credit_limit_inr = EXCLUDED.credit_limit_inr;
                        """,
                        (
                            cif_str,
                            cc_digits,
                            str(_pick(row, cust_hidx, cm["cc_type"]) or "Credit Card").strip(),
                            _to_decimal(_pick(row, cust_hidx, cm["cc_outstanding"]), Decimal("0.00")),
                            _to_decimal(_pick(row, cust_hidx, cm["cc_limit"]), Decimal("0.00")),
                            _format_date_str(_pick(row, cust_hidx, cm["cc_bill_date"])),
                            _format_date_str(_pick(row, cust_hidx, cm["cc_due_date"])),
                        ),
                    )
                    counts["credit_cards"] += 1

                fd_bal = _to_decimal(_pick(row, cust_hidx, cm["fd_balance"]))
                fd_mat = _to_date(_pick(row, cust_hidx, cm["fd_maturity_date"]))
                if fd_bal is not None and fd_mat is not None:
                    fd_ref_raw = _pick(row, cust_hidx, cm["fd_ref_last4"]) or cif_str[-4:]
                    fd_ref = re.sub(r"\W", "", str(fd_ref_raw))[-4:].zfill(4)
                    if not reset:
                        cur.execute("DELETE FROM fixed_deposits WHERE cif_id = %s;", (cif_str,))
                    cur.execute(
                        """
                        INSERT INTO fixed_deposits (cif_id, fd_ref_last4, principal_inr, interest_rate_pct, start_date, maturity_date)
                        VALUES (%s, %s, %s, %s, %s, %s);
                        """,
                        (
                            cif_str,
                            fd_ref,
                            fd_bal,
                            _to_decimal(_pick(row, cust_hidx, cm["fd_rate"]), Decimal("0.00")),
                            _to_date(_pick(row, cust_hidx, cm["fd_start_date"])),
                            fd_mat,
                        ),
                    )
                    counts["fixed_deposits"] += 1

                loan_bal = _to_decimal(_pick(row, cust_hidx, cm["loan_balance"]))
                if loan_bal is not None:
                    if not reset:
                        cur.execute("DELETE FROM loans WHERE cif_id = %s;", (cif_str,))
                    cur.execute(
                        """
                        INSERT INTO loans (cif_id, loan_type, outstanding_balance_inr, emi_amount_inr, emis_paid, emis_left, emi_due_date)
                        VALUES (%s, %s, %s, %s, %s, %s, %s);
                        """,
                        (
                            cif_str,
                            str(_pick(row, cust_hidx, cm["loan_type"]) or "RETAIL_LOAN").strip(),
                            loan_bal,
                            _to_decimal(_pick(row, cust_hidx, cm["emi_amount"]), Decimal("0.00")),
                            int(_pick(row, cust_hidx, cm["emis_paid"]) or 0),
                            int(_pick(row, cust_hidx, cm["emis_left"]) or 0),
                            _format_date_str(_pick(row, cust_hidx, cm["emi_due_date"])),
                        ),
                    )
                    counts["loans"] += 1

            txn_rows = iter(ws_txn.iter_rows(values_only=True))
            txn_hidx = _header_index(next(txn_rows))
            for row_num, row in enumerate(txn_rows, start=1):
                acct_no = _pick(row, txn_hidx, tm["account_number"])
                if not acct_no:
                    continue
                acct_hash, _ = _hash_account(str(acct_no), pepper)
                acct_uuid = acct_hash_to_uuid.get(acct_hash)
                if not acct_uuid:
                    raise ValueError(f"Orphan transaction at row {row_num}: account not found in Customer_Master")
                t_raw = str(_pick(row, txn_hidx, tm["txn_type"]) or "DEBIT").strip().upper()
                t_type = "CREDIT" if t_raw.startswith("C") else "DEBIT"
                cur.execute(
                    """
                    INSERT INTO transactions (account_id, txn_date, description, txn_type, amount_inr, source_row_num)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_row_num) DO NOTHING;
                    """,
                    (
                        acct_uuid,
                        _to_date(_pick(row, txn_hidx, tm["txn_date"])) or dt.date.today(),
                        str(_pick(row, txn_hidx, tm["description"]) or "TRANSACTION").strip()[:256],
                        t_type,
                        _to_decimal(_pick(row, txn_hidx, tm["amount"]), Decimal("0.00")),
                        row_num,
                    ),
                )
                counts["transactions"] += 1

        conn.commit()
    wb.close()
    return counts


if __name__ == "__main__":
    url = os.getenv("DATABASE_URL", "postgresql://auv:auv_local_pass@localhost:5432/au_vaani")
    pepper = os.getenv("SERVER_PEPPER_HEX", "dev-pepper")
    print(ingest_mock_bank(Path("data/processed/dev_seed/dev_seed_dummy_data.xlsx"), Path("data/ingestion/column_map.yaml"), url, pepper, reset=True))
