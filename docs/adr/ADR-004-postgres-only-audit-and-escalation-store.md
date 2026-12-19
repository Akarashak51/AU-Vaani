# ADR-004: PostgreSQL-Only Audit Trail, Escalation Queue & Reporting Store

* **Status:** Accepted (supersedes the DynamoDB / SQLite audit design in v1.0.1 docs)
* **Date:** 2026-12-12
* **Decision Makers:** Akarashak Mishra (`Akarashak's Team`)

## Context
The v1.0.1 docs stored the hash-chained audit trail and warm-handoff queue in Amazon DynamoDB (with a SQLite mirror for offline dev), while the mock bank, KB and rates already lived in PostgreSQL 16 + `pgvector`. That meant two datastores, two failure modes and two code paths (`AUDIT_BACKEND=sqlite|dynamodb`), and — critically — a card block and its audit record could not commit atomically.

## Options Considered
1. **DynamoDB (+ SQLite for dev):** Native append-only IAM story, but a second service to provision, secure and cost, a dev/prod behavioural gap, no cross-store transaction, and weak ad-hoc analytics for Task 6 friction reporting.
2. **MongoDB (as in the idea-phase deck):** Adds a third datastore with no capability PostgreSQL lacks for this workload.
3. **PostgreSQL only [CHOSEN]:** Audit, escalation and reporting tables live beside the bank data.

## Decision
Use the existing PostgreSQL 16 instance for everything persistent except ephemeral control-plane state (Redis). Migration `0002_audit_escalation_reporting` adds `interactions`, `audit_events`, `escalations`, `daily_metrics` and the `v_friction_unresolved_intents` view.

Immutability is enforced by database triggers (no `UPDATE`/`DELETE`/`TRUNCATE`; contiguous `seq`; `prev_hash` must equal the previous `event_hash`), plus a least-privilege runtime role. The `AUDIT_BACKEND` and `DYNAMODB_AUDIT_TABLE` settings are removed (19 env vars remain).

## Consequences
* **+** One datastore, identical in local Docker and AWS; one backup / PITR / KMS story.
* **+** Card mutation, `action_receipts` and audit event commit in one transaction — an action can never succeed without its audit record (fail closed).
* **+** Friction analytics and reporting are plain SQL over the same data (Task 6).
* **+** Saves the DynamoDB line item (`$42.86` 15-day sprint vs. `$43.11`).
* **−** Tamper resistance depends on DB roles: a superuser/owner could disable triggers. Mitigated by the non-owner runtime role and the nightly S3 (Object Lock-ready) hash-chain export, which makes any later tampering detectable.
* **−** Audit write volume shares RDS capacity; negligible at hackathon scale (< 1 GB). Tier 2 can partition `audit_events` by month or add a read replica.
