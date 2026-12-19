"""Loads verified structured Rates at a Glance JSON into PostgreSQL `official_rates`."""
from __future__ import annotations

import json
from pathlib import Path

import psycopg


def ingest_rates(rates_json_path: Path, sync_db_url: str, reset: bool = False) -> int:
    rows = json.loads(rates_json_path.read_text(encoding="utf-8"))
    dsn = sync_db_url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    inserted = 0
    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            # Single authoritative rate sheet: always full-replace inside one transaction (idempotent).
            cur.execute("TRUNCATE TABLE official_rates RESTART IDENTITY;")
            for r in rows:
                cur.execute(
                    """
                    INSERT INTO official_rates (
                        product_type, product_subtype, customer_segment,
                        slab_min_inr, slab_max_inr, tenure_min_days, tenure_max_days,
                        rate_pct, fee_inr, notes, effective_date, source_doc, source_page
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        r["product_type"], r.get("product_subtype"), r.get("customer_segment", "GENERAL"),
                        r.get("slab_min_inr"), r.get("slab_max_inr"),
                        r.get("tenure_min_days"), r.get("tenure_max_days"),
                        r.get("rate_pct"), r.get("fee_inr"), r.get("notes"),
                        r.get("effective_date", "2026-04-23"),
                        r.get("source_doc", "Rates at a Glance (23 April 2026)"),
                        int(r.get("source_page", 1)),
                    ),
                )
                inserted += 1
        conn.commit()
    return inserted
