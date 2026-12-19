"""Initial AU Vaani simulated core banking and hybrid KB schema (11 tables).

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-12
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL_UP = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE card_tier_mappings (
    account_type     VARCHAR(32) PRIMARY KEY,
    debit_card_tier  VARCHAR(64) NOT NULL,
    card_network     VARCHAR(32)
);

CREATE TABLE customers (
    cif_id            VARCHAR(32) PRIMARY KEY,
    full_name         VARCHAR(128) NOT NULL,
    mobile_normalized VARCHAR(10) NOT NULL UNIQUE,
    mobile_last4      CHAR(4) NOT NULL,
    customer_segment  VARCHAR(20) NOT NULL DEFAULT 'GENERAL'
                      CHECK (customer_segment IN ('GENERAL', 'SENIOR_CITIZEN')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE savings_accounts (
    account_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_id              VARCHAR(32) NOT NULL REFERENCES customers(cif_id) ON DELETE CASCADE,
    account_slot_no     SMALLINT NOT NULL CHECK (account_slot_no BETWEEN 1 AND 3),
    account_number_hash CHAR(64) NOT NULL UNIQUE,
    account_last4       CHAR(4) NOT NULL,
    account_type        VARCHAR(32) NOT NULL REFERENCES card_tier_mappings(account_type),
    balance_inr         NUMERIC(14, 2) NOT NULL CHECK (balance_inr >= 0),
    currency            CHAR(3) NOT NULL DEFAULT 'INR',
    UNIQUE (cif_id, account_slot_no)
);
CREATE INDEX idx_savings_cif ON savings_accounts(cif_id);

CREATE TABLE debit_cards (
    card_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_id           VARCHAR(32) NOT NULL REFERENCES customers(cif_id) ON DELETE CASCADE,
    account_id       UUID REFERENCES savings_accounts(account_id) ON DELETE SET NULL,
    card_last4       CHAR(4) NOT NULL,
    card_tier        VARCHAR(64) NOT NULL,
    block_status     VARCHAR(16) NOT NULL DEFAULT 'ACTIVE'
                     CHECK (block_status IN ('ACTIVE', 'TEMP_BLOCKED', 'PERM_BLOCKED')),
    block_reason     VARCHAR(200),
    ecom_enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    pos_enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    atm_enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (cif_id, card_last4)
);
CREATE INDEX idx_debit_cards_cif ON debit_cards(cif_id);

CREATE TABLE credit_cards (
    credit_card_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_id           VARCHAR(32) NOT NULL REFERENCES customers(cif_id) ON DELETE CASCADE,
    card_last4       CHAR(4) NOT NULL,
    card_type        VARCHAR(64) NOT NULL,
    outstanding_inr  NUMERIC(14, 2) NOT NULL CHECK (outstanding_inr >= 0),
    credit_limit_inr NUMERIC(14, 2) NOT NULL CHECK (credit_limit_inr >= 0),
    bill_date        VARCHAR(32),
    due_date         VARCHAR(32),
    UNIQUE (cif_id, card_last4)
);
CREATE INDEX idx_credit_cards_cif ON credit_cards(cif_id);

CREATE TABLE fixed_deposits (
    fd_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_id            VARCHAR(32) NOT NULL REFERENCES customers(cif_id) ON DELETE CASCADE,
    fd_ref_last4      CHAR(4) NOT NULL,
    principal_inr     NUMERIC(14, 2) NOT NULL CHECK (principal_inr >= 0),
    interest_rate_pct NUMERIC(5, 2) NOT NULL CHECK (interest_rate_pct >= 0),
    start_date        DATE,
    maturity_date     DATE NOT NULL
);
CREATE INDEX idx_fd_cif ON fixed_deposits(cif_id);

CREATE TABLE loans (
    loan_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_id                  VARCHAR(32) NOT NULL REFERENCES customers(cif_id) ON DELETE CASCADE,
    loan_type               VARCHAR(64) NOT NULL DEFAULT 'RETAIL_LOAN',
    outstanding_balance_inr NUMERIC(14, 2) NOT NULL CHECK (outstanding_balance_inr >= 0),
    emi_amount_inr          NUMERIC(12, 2) NOT NULL CHECK (emi_amount_inr >= 0),
    emis_paid               INTEGER NOT NULL CHECK (emis_paid >= 0),
    emis_left               INTEGER NOT NULL CHECK (emis_left >= 0),
    emi_due_date            VARCHAR(32)
);
CREATE INDEX idx_loans_cif ON loans(cif_id);

CREATE TABLE transactions (
    txn_id           BIGSERIAL PRIMARY KEY,
    account_id       UUID NOT NULL REFERENCES savings_accounts(account_id) ON DELETE CASCADE,
    txn_date         DATE NOT NULL,
    description      VARCHAR(256) NOT NULL,
    txn_type         VARCHAR(6) NOT NULL CHECK (txn_type IN ('CREDIT', 'DEBIT')),
    amount_inr       NUMERIC(14, 2) NOT NULL CHECK (amount_inr >= 0),
    source_row_num   INTEGER NOT NULL UNIQUE
);
CREATE INDEX idx_txn_acct_date ON transactions(account_id, txn_date DESC);

CREATE TABLE action_receipts (
    receipt_id       VARCHAR(32) PRIMARY KEY,
    idempotency_key  VARCHAR(64) NOT NULL UNIQUE,
    interaction_id   VARCHAR(32) NOT NULL,
    cif_id           VARCHAR(32) NOT NULL REFERENCES customers(cif_id),
    card_id          UUID NOT NULL REFERENCES debit_cards(card_id),
    action_type      VARCHAR(32) NOT NULL,
    previous_state   JSONB NOT NULL,
    new_state        JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE official_rates (
    rate_id          SERIAL PRIMARY KEY,
    product_type     VARCHAR(32) NOT NULL,
    product_subtype  VARCHAR(64),
    customer_segment VARCHAR(20) NOT NULL DEFAULT 'GENERAL',
    slab_min_inr     NUMERIC(16, 2),
    slab_max_inr     NUMERIC(16, 2),
    tenure_min_days  INTEGER,
    tenure_max_days  INTEGER,
    rate_pct         NUMERIC(6, 3),
    fee_inr          NUMERIC(12, 2),
    notes            TEXT,
    effective_date   DATE NOT NULL DEFAULT '2026-04-23',
    source_doc       VARCHAR(128) NOT NULL DEFAULT 'Rates at a Glance (23 April 2026)',
    source_page      INTEGER NOT NULL
);
CREATE INDEX idx_rates_lookup ON official_rates(product_type, customer_segment, effective_date);

CREATE TABLE kb_chunks (
    chunk_id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_name                     VARCHAR(128) NOT NULL,
    product_category             VARCHAR(32) NOT NULL
                                 CHECK (product_category IN ('CASA_TD', 'ASSETS', 'MF_INS_3IN1', 'RATES')),
    section_title                VARCHAR(256),
    page_number                  INTEGER,
    chunk_index                  INTEGER NOT NULL,
    content                      TEXT NOT NULL,
    requires_profile_disclaimer  BOOLEAN NOT NULL DEFAULT FALSE,
    embedding                    VECTOR(1024),
    content_tsv                  TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
);
CREATE INDEX idx_kb_embedding_hnsw ON kb_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX idx_kb_tsv_gin ON kb_chunks USING gin (content_tsv);
CREATE INDEX idx_kb_category ON kb_chunks(product_category);
"""


def upgrade() -> None:
    op.execute(DDL_UP)


def downgrade() -> None:
    for tbl in (
        "kb_chunks",
        "official_rates",
        "action_receipts",
        "transactions",
        "loans",
        "fixed_deposits",
        "credit_cards",
        "debit_cards",
        "savings_accounts",
        "customers",
        "card_tier_mappings",
    ):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
