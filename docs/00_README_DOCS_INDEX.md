# AU Vaani — Engineering & Compliance Documentation Index

| Field | Value |
| :--- | :--- |
| **Project Name** | AU Vaani — Zero-Bypass Multilingual Inbound Voice Banking Agent |
| **Event** | AUreka: Hackathon by AU Small Finance Bank (Prototype Phase: Dec 10–20, 2026) |
| **Track / Use Case** | Track 3: Multilingual Inbound Voice Agent Challenge (`UC3`) |
| **Team** | Akarashak's Team (Team Leader: Akarashak Mishra, Solo Entry) |
| **Primary Cloud Region** | AWS `ap-south-1` (Mumbai, India) |
| **Document Suite Version** | `v1.0.1` (Phase 1 Baseline) |
| **Last Verified** | 2026-12-12 (IST) |
| **Environment Disclaimer** | Hackathon Prototype — Simulated Core Banking Integration Using Approved Synthetic Data Only |
| **Official Input Bundle Status** | Section 3 bundle requested from HackerEarth Support on `2026-12-12`; Step 2 uses temporary `--dev-seed` until official `--reset` |

---

## 1. Quick 5-Minute Reading Path (For Jury Evaluators)

1. **Product Scope & Rubric Fit:** Start with [01_PRD.md](./01_PRD.md) for exact requirements (`FR-01`–`FR-32`), the 4 mandatory MVP journeys, and non-goals.
2. **System Architecture & AWS Stack:** Read [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md) for the four-zone isolated AWS `ap-south-1` topology, latency budget (`1,050 ms` KB / `1,110 ms` tool median target), and verified ₹/call unit economics.
3. **Why the LLM Cannot Bypass Security:** Inspect [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md) for the server-side Redis finite-state machine, atomic Lua confirmation script, isolated hashed OTP protocol, and PII masking rules.
4. **Threat Model & RBI/DPDP Governance:** Review [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md) and [07_COMPLIANCE_RBI_DPDP.md](./07_COMPLIANCE_RBI_DPDP.md) for STRIDE, OWASP LLM Top 10, the 20-case red-team matrix, RBI responsible-AI alignment, and DPDP Act 2023 / Rules 2025 controls.
5. **Model Card & Benchmark Protocol:** Check [08_MODEL_CARD_VENDORS.md](./08_MODEL_CARD_VENDORS.md) for the reproducible 30-scenario benchmark suite covering `Rec1`, `Rec2_Eng`, and `Rec3_Eng_Hin`.

---

## 2. Complete Document Catalog

| # | File | Scope & Primary Audience | Status |
| :---: | :--- | :--- | :---: |
| 00 | [00_README_DOCS_INDEX.md](./00_README_DOCS_INDEX.md) | Master catalog, judge guide, end-to-end traceability matrix | Baseline v1.0 |
| 01 | [01_PRD.md](./01_PRD.md) | Vision, personas, `FR-01`–`FR-32`, `NFR-01`–`NFR-15`, MVP journeys, non-goals | Baseline v1.0 |
| 02 | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md) | AWS `ap-south-1` architecture, VPC/SG, sequence flows, barge-in, scaling, latency & cost | Baseline v1.0 |
| 03 | [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md) | Redis FSM, atomic Lua token script, OTP HMAC protocol, RBAC/IDOR, PII masking, FD math | Baseline v1.0 |
| 04 | [04_API_AND_WS_CONTRACT.md](./04_API_AND_WS_CONTRACT.md) | REST OpenAPI contracts, binary PCM WebSocket framing, Supervisor WS, LLM tool schemas | Baseline v1.0 |
| 05 | [05_DATA_DICTIONARY.md](./05_DATA_DICTIONARY.md) | Excel/PDF/audio input mapping, PostgreSQL 16 + `pgvector` DDL (incl. audit trail, escalation queue & reporting tables), ETL checks | Baseline v1.0 |
| 06 | [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md) | Trust boundaries, STRIDE (`T-01`–`T-14`), OWASP LLM Top 10, IAM policy, 20 red-team cases | Baseline v1.0 |
| 07 | [07_COMPLIANCE_RBI_DPDP.md](./07_COMPLIANCE_RBI_DPDP.md) | RBI AI governance, DPDP Act 2023 / Rules 2025, EN/HI/Hinglish consent scripts, trademark policy | Baseline v1.0 |
| 08 | [08_MODEL_CARD_VENDORS.md](./08_MODEL_CARD_VENDORS.md) | AI Model Card, vendor/dependency register, reproducible 30-scenario benchmark specification | Baseline v1.0 |
| 09 | [09_AWS_INFRA_REQUEST.md](./09_AWS_INFRA_REQUEST.md) | Finale USD 100 AWS credit & ChatGPT API request sheet, itemized sizing & budget controls | Ready to Submit |
| 10 | [10_RUNBOOK_DEPLOYMENT.md](./10_RUNBOOK_DEPLOYMENT.md) | Env vars, local Docker quickstart, Terraform `ap-south-1` deploy, alarms, kill-switch playbooks | Baseline v1.0 |
| 11 | [11_AWS_FREE_TIER_SETUP.md](./11_AWS_FREE_TIER_SETUP.md) | Dec 2026 AWS Free Tier ($200 credit plan), 100% AWS-native stack & cost-trap controls | Baseline v1.0 |
| 12 | [12_HACKATHON_AWS_SANDBOX_GUIDE.md](./12_HACKATHON_AWS_SANDBOX_GUIDE.md) | Official AUreka Searce-managed AWS SSO portal, USD 100 budget alerts, SCPs & support | Baseline v1.0 |
| A1 | [adr/ADR-001-pluggable-voice-pipeline.md](./adr/ADR-001-pluggable-voice-pipeline.md) | Modular pluggable voice pipeline (`AWS` / `Sarvam` / `OpenAI`) vs. single-vendor lock-in | Accepted |
| A2 | [adr/ADR-002-postgres-pgvector-and-sql-rates.md](./adr/ADR-002-postgres-pgvector-and-sql-rates.md) | RDS PostgreSQL + `pgvector` + SQL rates table vs. pure RAG / OpenSearch Serverless | Accepted |
| A3 | [adr/ADR-003-redis-fsm-non-bypassable-control-plane.md](./adr/ADR-003-redis-fsm-non-bypassable-control-plane.md) | Server-side Redis FSM + 2-step atomic confirmation vs. prompt-only guardrails | Accepted |
| A4 | [adr/ADR-004-postgres-only-audit-and-escalation-store.md](./adr/ADR-004-postgres-only-audit-and-escalation-store.md) | PostgreSQL-only audit, escalation & reporting store (replaces DynamoDB / SQLite) | Accepted |
| N1 | [../NOTICE.md](../NOTICE.md) | Third-party trademarks, synthetic-data notice, non-imitative voice & open-source attributions | Baseline v1.0 |

---

## 3. End-to-End UC3 Traceability Matrix

| UC3 Requirement | Evaluation Weight | Primary Design Docs | Planned Backend / Frontend Module | Verification Artifact |
| :--- | :---: | :--- | :--- | :--- |
| **Task 1:** Real-time voice pipeline (EN/HI/Hinglish, noise, non-imitative voice, barge-in) | 30% CX + 20% Multilingual | [01_PRD.md](./01_PRD.md), [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [ADR-001](./adr/ADR-001-pluggable-voice-pipeline.md) | `backend/app/voice/`, `backend/app/providers/`, `frontend/src/components/softphone/` | Sample audio (`Rec1`, `Rec2_Eng`, `Rec3_Eng_Hin`) + live barge-in test |
| **Task 2:** Conversation understanding, multi-turn context, disambiguation, fallback & closure | 30% CX + 20% Multilingual | [01_PRD.md](./01_PRD.md), [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md), [04_API_AND_WS_CONTRACT.md](./04_API_AND_WS_CONTRACT.md) | `backend/app/dialogue/` | 30-scenario benchmark (`benchmarks/scenarios.json`) |
| **Task 3:** Grounded KB Q&A, concise speech, product recommendations, no invented rates | 20% Banking Outcome | [01_PRD.md](./01_PRD.md), [05_DATA_DICTIONARY.md](./05_DATA_DICTIONARY.md), [ADR-002](./adr/ADR-002-postgres-pgvector-and-sql-rates.md) | `backend/app/kb/`, `data/ingestion/` | 100% rate parity audit vs. Rates at a Glance (23 Apr 2026) |
| **Task 4:** Simulated mock bank integration, personal lookups, debit card controls & verified outcomes | 20% Banking Outcome | [04_API_AND_WS_CONTRACT.md](./04_API_AND_WS_CONTRACT.md), [05_DATA_DICTIONARY.md](./05_DATA_DICTIONARY.md) | `backend/app/mock_bank/` | `pytest tests/integration/` + row-count reconciliation (`100` / `1,742`) |
| **Task 5:** Non-bypassable auth, explicit confirmation, masking, encryption, data minimization, no PIN/CVV/OTP leak | 15% Security & Auditability | [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md), [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md), [07_COMPLIANCE_RBI_DPDP.md](./07_COMPLIANCE_RBI_DPDP.md), [ADR-003](./adr/ADR-003-redis-fsm-non-bypassable-control-plane.md) | `backend/app/control_plane/`, `backend/app/security/` | 20-case red-team suite (`RT-01`–`RT-20`) |
| **Task 6:** Warm human escalation with context, unique audit record, reporting DB & friction analytics | 15% Security + 5% Innovation | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [05_DATA_DICTIONARY.md](./05_DATA_DICTIONARY.md), [07_COMPLIANCE_RBI_DPDP.md](./07_COMPLIANCE_RBI_DPDP.md) | `backend/app/escalation/`, `backend/app/audit/`, `frontend/src/components/console/` | Supervisor WS handoff test + SHA-256 chain verification |
| **Operational Viability & Benchmark:** Latency telemetry, scale readiness, ₹/call cost, reproducible failures/limits | 10% Viability + 5% Demo | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [08_MODEL_CARD_VENDORS.md](./08_MODEL_CARD_VENDORS.md), [09_AWS_INFRA_REQUEST.md](./09_AWS_INFRA_REQUEST.md), [10_RUNBOOK_DEPLOYMENT.md](./10_RUNBOOK_DEPLOYMENT.md) | `backend/app/telemetry/`, `infra/terraform/`, `benchmarks/` | CloudWatch dashboard + `benchmarks/reports/latest.md` + 10–15 WS load smoke test |

---

## 4. Document Conventions & Verification Flags

* **RFC 2119 Keywords:** `MUST`, `MUST NOT`, `SHOULD`, `MAY` carry strict engineering enforcement meaning across all specifications.
* **Pending Raw-Input Verification (`[VERIFY-STEP-2]`):** Items that depend on opening the unmodified HackerEarth Excel workbook or PDF tables (such as exact raw Excel column header spelling or specific TDS wording in the CASA + TD KB) are explicitly marked `[VERIFY-STEP-2]` so zero schema guesses are presented as verified facts.
* **Currency & Timezone:** Monetary values use INR (`₹`) with Indian numbering (`₹2,50,000`) for banking and AI unit economics, and USD (`$`) for AWS billing estimates. Timestamps use UTC (`ISO 8601` ending in `Z`) in APIs/databases and `IST (UTC+05:30)` for operational schedules.
