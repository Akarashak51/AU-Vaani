"""Unified CLI entrypoint for AU Vaani ETL pipeline."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from data.ingestion.generate_dev_seed import generate_dev_seed
from data.ingestion.ingest_kb import ingest_kb_dir
from data.ingestion.ingest_mock_bank import ingest_mock_bank
from data.ingestion.ingest_rates import ingest_rates


def main() -> None:
    parser = argparse.ArgumentParser(description="AU Vaani ETL Runner")
    parser.add_argument("--dev-seed", action="store_true", help="Generate & ingest temporary dev-only synthetic seed")
    parser.add_argument("--reset", action="store_true", help="Truncate target tables before ingesting")
    parser.add_argument("--reset-bank-only", action="store_true", help="Reload only customer/card/transaction tables")
    parser.add_argument("--embed-mode", choices=["mock", "bedrock"], default="mock")
    args = parser.parse_args()

    db_url = os.getenv("DATABASE_URL", "postgresql://auv:auv_local_pass@localhost:5432/au_vaani")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    pepper = os.getenv("SERVER_PEPPER_HEX", "0123456789abcdef")
    region = os.getenv("AWS_REGION", "ap-south-1")
    cmap = Path("data/ingestion/column_map.yaml")

    if args.dev_seed:
        print("[WARN] Using TEMPORARY DEV-ONLY SEED. Replace with official UC3 bundle before submission.")
        paths = generate_dev_seed(Path("data/processed/dev_seed"))
        excel_path, rates_path, kb_dir = paths["excel"], paths["rates"], paths["kb_dir"]
    else:
        raw_excels = sorted(Path("data/raw").glob("*.xlsx"))
        if not raw_excels:
            raise FileNotFoundError(
                "No official .xlsx file found in data/raw/. Place the HackerEarth UC3 Excel workbook "
                "in data/raw/ OR run with --dev-seed for temporary local development."
            )
        excel_path = raw_excels[0]
        rates_path = Path("data/processed/rates_2026_04_23.json")
        kb_dir = Path("data/raw/kb") if (Path("data/raw/kb")).exists() else Path("data/raw")

    bank_counts = ingest_mock_bank(excel_path, cmap, db_url, pepper, reset=(args.reset or args.reset_bank_only))
    print("[OK] Mock bank ingested:", bank_counts)

    if not args.reset_bank_only:
        if rates_path.exists():
            n_rates = ingest_rates(rates_path, db_url, reset=args.reset)
            print(f"[OK] Official rates ingested: {n_rates} rows")
        else:
            print(f"[SKIP] Rates JSON not found at {rates_path}")

        n_chunks = ingest_kb_dir(kb_dir, db_url, embed_mode=args.embed_mode, region=region, reset=args.reset)
        print(f"[OK] KB chunks ingested: {n_chunks} chunks (embed_mode={args.embed_mode})")


if __name__ == "__main__":
    main()
