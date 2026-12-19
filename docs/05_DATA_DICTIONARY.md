# 05 — Data Dictionary, Source Mapping & Database Schema

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-DATA-005` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Relational + Vector Store** | PostgreSQL 16 + `pgvector` (RDS `db.t3.micro` in `ap-south-1`) |
| **Audit, Escalation & Reporting Store** | Same PostgreSQL 16 instance — migration `0002` ([ADR-004](./adr/ADR-004-postgres-only-audit-and-escalation-store.md)) |
| **Ephemeral State Store** | ElastiCache Valkey / Redis 7 (see [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md)) |
| **Related Docs** | [01_PRD.md](./01_PRD.md), [04_API_AND_WS_CONTRACT.md](./04_API_AND_WS_CONTRACT.md), [ADR-002](./adr/ADR-002-postgres-pgvector-and-sql-rates.md), [ADR-004](./adr/ADR-004-postgres-only-audit-and-escalation-store.md) |

---

## 1. Official Hackathon Input Inventory

All data stored and served in the submitted prototype MUST originate **exclusively** from the official approved UC3 inputs below. *(Status as of `2026-12-12`: only the UC3 problem statement PDF is visible in the portal; the Section 3 bundle has been requested from HackerEarth support. During local Step 2 development, `data/ingestion/generate_dev_seed.py` creates a clearly labeled temporary dev-only seed that MUST be purged and replaced via `run_all.py --reset` once the official bundle arrives.)*

| Input Artifact | Format | Expected Volume | Target Storage | PII Classification |
| :--- | :---: | :--- | :--- | :--- |
| `Inbound Voice Agent Dummy Data` — Sheet: `Customer_Master` | `.xlsx` | **100** synthetic customers | `customers`, `savings_accounts`, `fixed_deposits`, `loans`, `debit_cards`, `credit_cards` | `CONFIDENTIAL_PII` *(synthetic)* |
| `Inbound Voice Agent Dummy Data` — Sheet: `Last_5_Transactions` | `.xlsx` | **1,742** transactions | `transactions` | `CONFIDENTIAL_PII` *(synthetic)* |
| `Inbound Voice Agent Dummy Data` — Account-to-Debit-Card Map | `.xlsx` | **6** account types → **5** card tiers | `card_tier_mappings` | `PUBLIC` |
| `Inbound Voice Agent Dummy Data` — `Data Dictionary` | `.xlsx` | Field metadata | Verified against column mapper in `data/ingestion/column_map.yaml` | `INTERNAL` |
| `CASA + TD KB` | PDF/Doc | Savings & Term Deposits KB | `kb_chunks` + S3 raw bucket | `PUBLIC` |
| `Assets KB` | PDF/Doc | Retail Loans & Assets KB | `kb_chunks` + S3 raw bucket | `PUBLIC` |
| `MF, HI, LI and 3-in-1 KB` | PDF/Doc | Mutual Funds, Health/Life Insurance, 3-in-1 | `kb_chunks` + S3 raw bucket | `PUBLIC` |
| `Rates at a Glance` *(effective 23 April 2026)* | PDF | Slabs, tenures, interest rates & fees | `official_rates` (SQL) + `data/processed/rates_2026_04_23.json` | `PUBLIC` |
| Sample Audio Recordings (`Rec1`, `Rec2_Eng`, `Rec3_Eng_Hin`) | Audio | 3 official reference files | S3 test-audio prefix + `benchmarks/` | `INTERNAL` |

---

## 2. Official Account-to-Debit-Card Tier Lookup

| `account_type` | `debit_card_tier` | Card Network |
| :--- | :--- | :--- |
| `BSBDA` | `RuPay Classic` | RuPay |
| `Vikaas` | `RuPay Classic` | RuPay |
| `Digital` | `RuPay Platinum` | RuPay |
| `Value` | `Visa Gold` | Visa |
| `Platinum` | `Platinum Debit Card` | `[VERIFY-STEP-2]` |
| `Royale` | `Royale Debit Card` | `[VERIFY-STEP-2]` |

---

## 3. Source-to-Target Field Mapping (`Customer_Master` & `Last_5_Transactions`)

> **`[VERIFY-STEP-2]`:** Exact Excel header strings (spaces, underscores, capitalization, wide columns like `Savings_Acct_1_No`, `Savings_Acct_2_No`, `Savings_Acct_3_No`) will be mapped cleanly via `data/ingestion/column_map.yaml` once the workbook is inspected in Step 2.

| Source Sheet | Conceptual Source Field | Target Table.Column | Exposure to LLM | Masking Rule |
| :--- | :--- | :--- | :---: | :--- |
| `Customer_Master` | CIF ID | `customers.cif_id` | Never raw | `CIF***{last3}` in logs/UI |
| `Customer_Master` | Customer Name | `customers.full_name` | First name / polite greeting post-auth | `R. Sharma` in audit logs |
| `Customer_Master` | Mobile Number | `customers.mobile_normalized` + `mobile_last4` | Never raw | `XXXXXX{last4}` |
| `Customer_Master` | Savings Account 1–3 Number | `savings_accounts.account_number_hash` + `account_last4` | `account_last4` only | `XXXX{last4}` |
| `Customer_Master` | Savings Account 1–3 Type | `savings_accounts.account_type` | Post-auth | None |
| `Customer_Master` | Savings Account 1–3 Balance | `savings_accounts.balance_inr` | Only when requested post-auth | `Decimal(14,2)` |
| `Customer_Master` | FD Balance | `fixed_deposits.principal_inr` | Only when requested post-auth | `Decimal(14,2)` |
| `Customer_Master` | FD Interest Rate | `fixed_deposits.interest_rate_pct` | Only when requested post-auth | `Decimal(5,2)` |
| `Customer_Master` | FD Maturity Date | `fixed_deposits.maturity_date` | Only when requested post-auth | `YYYY-MM-DD` |
| `Customer_Master` | Loan Balance | `loans.outstanding_balance_inr` | Only when requested post-auth | `Decimal(14,2)` |
| `Customer_Master` | EMI Amount / Paid / Left / Due Date | `loans.emi_amount_inr`, `emis_paid`, `emis_left`, `emi_due_date` | Only when requested post-auth | Exact values |
| `Customer_Master` | Debit Card Last 4 Digits | `debit_cards.card_last4` | Post-auth | Already last 4 |
| `Customer_Master` | Debit Card ECOM / POS / ATM Status | `debit_cards.ecom_enabled`, `pos_enabled`, `atm_enabled` | Post-auth | Boolean |
| `Customer_Master` | Credit Card Last 4 Digits & Type | `credit_cards.card_last4`, `card_type` | Post-auth | Already last 4 |
| `Customer_Master` | Credit Card Outstanding / Limit / Bill Date / Due Date | `credit_cards.*` | Only when requested post-auth | `Decimal(14,2)` / `DATE` |
| `Last_5_Transactions` | Account Number | `transactions.account_id` (FK) | Masked `account_last4` only | `XXXX{last4}` |
| `Last_5_Transactions` | Date, Description, Credit/Debit, Amount | `transactions.txn_date`, `description`, `txn_type`, `amount_inr` | Max 5 rows for disambiguated acct | Exact values |

---

## 4. PostgreSQL 16 + `pgvector` Production DDL

```sql
-- Schema: au_vaani_sim (Simulated Core Banking + Hybrid Knowledge Base)
-- Note: Synthetic data only for AUreka Hackathon Track 3 (UC3)

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE card_tier_mappings (
    account_type     VARCHAR(32) PRIMARY KEY,
    debit_card_tier  VARCHAR(64) NOT NULL,
    card_network     VARCHAR(32)
);

CREATE TABLE customers (
    cif_id           VARCHAR(32) PRIMARY KEY,
    full_name        VARCHAR(128) NOT NULL,
    mobile_normalized VARCHAR(10) NOT NULL UNIQUE,
    mobile_last4     CHAR(4) NOT NULL,
    customer_segment VARCHAR(20) NOT NULL DEFAULT 'GENERAL'
                     CHECK (customer_segment IN ('GENERAL', 'SENIOR_CITIZEN')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
```

*(Note: `account_number_hash` stores `SHA-256(normalized_account_number + server_salt)` so raw full synthetic account numbers do not even need to be queried at runtime — only `account_last4` is stored in plaintext! Embedding dimension `VECTOR(1024)` matches Amazon Titan Text Embeddings V2; adjustable in Alembic migration if another embedding model is selected.)*

---

## 5. PostgreSQL Audit Trail, Escalation Queue & Reporting (Alembic `0002`)

All audit, handoff-queue and analytics data lives in the **same PostgreSQL 16 database** as the mock bank ([ADR-004](./adr/ADR-004-postgres-only-audit-and-escalation-store.md)). Because everything shares one database, a card mutation, its `action_receipts` row and its `audit_events` row commit in a **single ACID transaction**.

| Table | Key | Purpose / Key Columns |
| :--- | :--- | :--- |
| `interactions` | `interaction_id` (`AUV-YYYYMMDD-XXXXX`, CHECK-enforced) | One summary row per call: `started_at`, `ended_at`, `language_primary`, `auth_outcome`, `cif_masked`, `consent_granted`, `intents` (JSONB array), `outcome` (`ANSWERED\|ACTION_DONE\|ESCALATED\|ABANDONED`), `escalated_dept`, `avg_ttfa_ms`, `p95_ttfa_ms`, `est_cost_inr`, `tail_hash`, `pii_redacted` (CHECK `true`). Mutable until the call closes. |
| `audit_events` | `(interaction_id, seq)` | **Append-only, hash-chained.** `ts`, `event_type`, `turn_id`, `actor` (`CALLER\|AGENT\|POLICY_GATEWAY\|MOCK_BANK\|SYSTEM`), `payload_masked` (JSONB), `latency_ms`, `prev_hash`, `event_hash`. |
| `escalations` | `escalation_id` (BIGSERIAL) | Warm-handoff ticket: `department` (`CARDS_AND_FRAUD\|LOANS_AND_EMI\|CASA_OPS\|WEALTH_INSURANCE_MF`), `status` (`OPEN\|ACKNOWLEDGED\|RESOLVED`), `priority`, `trigger_reason`, `summary_bullets`, `actions_completed`, `recommended_next_step`. |
| `daily_metrics` | `(day, metric_name)` | Atomic upsert counters (`INSERT ... ON CONFLICT DO UPDATE SET value = value + 1`) for the Friction Analytics dashboard. |
| `v_friction_unresolved_intents` | view | Per-intent call count and escalated/abandoned count (FR-32). |

**Indexes (replace the former DynamoDB GSIs):**

* `idx_escalation_queue (department, status, created_at)` — feeds the live Supervisor Queue.
* `idx_interactions_outcome_time (outcome, started_at DESC)` — resolved vs. escalated reporting and export.
* `idx_audit_events_type_ts (event_type, ts DESC)` — blocked-attempt and error analytics.

**Database-enforced integrity (not application code):**

* `trg_audit_events_no_update_delete` / `trg_audit_events_no_truncate` reject `UPDATE`, `DELETE` and `TRUNCATE` on `audit_events`.
* `trg_audit_events_chain` (per-interaction advisory lock) requires the first event to have `seq = 0` and `prev_hash = "0" * 64`, and every later event to have `seq = last_seq + 1` and `prev_hash = last event_hash`. Gaps, forks and replays are rejected at insert time.
* The runtime role (`auv_app`) is a non-superuser, non-owner with `INSERT, SELECT` only on `audit_events` ([06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md)); owners and superusers can disable triggers, so the app must never connect as one.
* The application computes `event_hash`; the `/audits/{id}/verify` endpoint recomputes the chain end-to-end. ETL `--reset` never touches these tables.

**Tamper-Evident Hash Chain Formula:**
```text
event_0.prev_hash = "0" * 64
event_n.event_hash = SHA256(event_n.prev_hash + "|" + canonical_json(seq, ts, event_type, actor, payload_masked))
```
Canonical JSON uses UTF-8 encoding with `sort_keys=True` and `separators=(",", ":")`.

---

## 6. ETL Ingestion & Reconciliation Checklist (Step 2 Exit Gate)

| Check ID | Assertion | Blocking? |
| :--- | :--- | :---: |
| `ETL-01` | `SELECT COUNT(*) FROM customers` equals **100** | Yes |
| `ETL-02` | Every customer has `1 <= savings_account_count <= 3` (or `0` if legitimately blank in Excel — logged) | Yes |
| `ETL-03` | `SELECT COUNT(*) FROM transactions` equals **1,742** with zero orphan foreign keys | Yes |
| `ETL-04` | Every `savings_accounts.account_type` joins cleanly to `card_tier_mappings` | Yes |
| `ETL-05` | Zero negative balances, negative EMI counts, or invalid `credit/debit` enum strings | Yes |
| `ETL-06` | `debit_cards.card_tier` matches mapped tier from its linked savings account type | Yes |
| `ETL-07` | 100% of rows in `official_rates` spot-checked manually against `Rates at a Glance (23 April 2026)` PDF | Yes |
| `ETL-08` | Zero empty `kb_chunks`, zero `NULL` embeddings, non-zero page citations on every chunk | Yes |
| `ETL-09` | ETL script is strictly **idempotent** (`--reset` cleanly reloads deterministic state for demo resets) | Yes |
