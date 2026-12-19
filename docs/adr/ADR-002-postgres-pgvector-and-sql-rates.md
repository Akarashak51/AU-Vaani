# ADR-002: RDS PostgreSQL + `pgvector` + Deterministic SQL Rates vs. Pure RAG / OpenSearch

* **Status:** Accepted
* **Date:** 2026-12-12
* **Decision Makers:** Akarashak Mishra (`Akarashak's Team`)

## Context
Task 3 requires answering questions from 3 narrative product KB documents (*CASA+TD*, *Assets*, *MF/HI/LI & 3-in-1*) **and** *Rates at a Glance (effective 23 April 2026 PDF)* with zero invented interest rates or charges. Task 4 requires ACID stateful storage for 100 synthetic customers, 1,742 transactions, and debit card controls — all inside a `$100` AWS credit envelope.

## Options Considered
1. **Option A — Pure Vector RAG (including PDF rate tables) on Amazon OpenSearch Serverless:** Poor accuracy on dense multi-column numeric slab tables (chunk boundary splits corrupt tenure-to-rate pairs), and OpenSearch Serverless imposes a `~$350+/month` minimum OCU floor — instantly blowing the `$100` budget.
2. **Option B — Separate SQLite + Local FAISS File:** Free and simple, but poor fit for multi-container ECS scaling, concurrent `SELECT ... FOR UPDATE` card locking, or cloud-native managed backup/encryption narratives.
3. **Option C — Single RDS PostgreSQL 16 with `pgvector` (HNSW) + `tsvector` + Normalized `official_rates` SQL Table [CHOSEN]:** Narrative KB chunks use hybrid BM25 + dense cosine search (RRF) inside Postgres; numeric rates/fees live in a typed, manually verified SQL table queried via `get_official_rate()`.

## Decision
Adopt **Option C** (`db.t3.micro` in `ap-south-1`, `$15.17/mo` or `~$7.59` for 15 days).

## Consequences
* **Positive:** Eliminates rate-table RAG hallucinations (`100%` numerical parity with the 23 April 2026 PDF), saves `> $300/month` vs. OpenSearch Serverless, keeps ACID locks (`SELECT ... FOR UPDATE`) for card mutations, and unifies backups/KMS encryption under one managed relational engine.
* **Negative:** Requires careful one-time ETL parsing and manual verification of *Rates at a Glance (23 April 2026)* PDF tables during Step 2 (an intentional quality gate). At multi-million-document enterprise scale, the KB layer can later be offloaded to dedicated vector storage without changing the `kb/` service contract.
