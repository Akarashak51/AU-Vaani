# AUreka Prototype Phase — Portal Submission Text (`v1.1.2`)

**Fill in these 3 items BEFORE pasting into HackerEarth (only you can supply them):**

| Field | Your Value to Fill In |
| :--- | :--- |
| GitHub Repository URL | `TODO_ADD_PUBLIC_OR_SHARED_GITHUB_URL` |
| 1080p Demo Video URL | `TODO_ADD_DEMO_VIDEO_URL` |
| Live URL field | Type exactly: `Local demo - Windows 11 + WSL2, no Docker (see docs/13_RUN_LOCAL_WSL_NO_DOCKER.md)` |

The live-AWS measurements field is already answered honestly below (AWS credits were not yet provisioned).

---

## 1. Project Title
```text
AU Vaani: Zero-Bypass Multilingual Inbound Voice Banking Agent
```

## 2. Theme / Track
Select **`Multilingual Inbound Voice Agent Challenge`** (or **`Artificial Intelligence and Generative AI`** if the dropdown shows overarching themes).

## 3. Team Synopsis
```text
Solo full-stack and AI systems engineer specializing in low-latency backend architectures, deterministic security guardrails, and AWS-native deployments. Built AU Vaani—a multilingual inbound voice banking prototype in English, Hindi, and Hinglish powered by Amazon Bedrock Converse tool calling, Amazon Transcribe Streaming, and Amazon Polly Neural behind a non-bypassable Redis/Lua control plane and trigger-immutable PostgreSQL audit logs.
```

## 4. Prototype Description (Review & Replace TODOs Before Submitting)
```markdown
## The Problem
Bank helpline callers face rigid IVR trees, repeated verification across transfers, and friction when speaking naturally in Hindi, Hinglish, or regional Indian languages. Naive LLM voice wrappers cannot solve this safely—they can hallucinate interest rates, succumb to prompt injection, leak full account numbers, or trigger wrong card actions when a caller asks a status question or negates a command.

## Our Solution: AU Vaani (v1.1.2)
**AU Vaani** is a full-stack, AWS-native (`ap-south-1` Mumbai) multilingual inbound voice banking prototype engineered as a **regulated banking control plane first and a conversational AI second**. It pairs real-time AWS speech and Bedrock tool calling with a deterministic server-side Redis/Lua Policy Gateway that the LLM cannot bypass.

## Core Implemented Components
* **AWS-Native Voice Pipeline (`backend/app/voice/`, `backend/app/providers/`):** Bidirectional `16 kHz int16` mono PCM WebSocket (`/ws/call/{session_id}`, 512-sample / 32 ms frames), VAD barge-in (320 ms pre-roll buffer, 192 ms sustained speech gate), clause-level streaming TTS chunker, circuit breakers, **Amazon Transcribe Streaming** (`en-IN`/`hi-IN`), **Amazon Polly Neural `Kajal`** (non-imitative bilingual voice with LRU cache), and `ffmpeg` `.m4a` decoding for replaying the official sample recordings (`Rec1.m4a`, `Rec2_Eng.m4a`, `Rec3_Eng_Hin.m4a`). Defaults to live AWS voice. When AWS is unavailable, an opt-in **free offline voice mode** (`?mock=1`, `APP_ENV=local`) uses the browser's built-in speech recognition and speech synthesis (Edge/Chrome) with the same non-bypassable control plane, and an optional local Whisper model transcribes the three sample recordings with no AWS.
* **Amazon Bedrock Tool Calling + Transparent Fallback (`backend/app/dialogue/`):** Runs a bounded 4-round **Amazon Bedrock Converse** tool-calling loop (`in.anthropic.claude-haiku-4-5-20251001-v1:0`, India cross-Region profile `ap-south-1` ↔ `ap-south-2`, optional Guardrails) where every `toolUse` executes strictly through `PolicyGateway`. When running locally without AWS credentials (`USE_BEDROCK_LLM=auto`), it falls back to a deterministic multilingual NLU (`en-IN` / Devanagari `hi-IN` / `hinglish`) and surfaces the active `nlu_engine` transparently on `/api/v1/ready` and every turn response.
* **Non-Bypassable Security & Control Plane (`backend/app/control_plane/`, `backend/app/security/`):** Server-side Redis/Valkey FSM (`UNVERIFIED → OTP_PENDING → AUTH_VERIFIED → ACTION_STAGED → CONFIRMED_EXECUTED`), fail-closed `503` behavior, atomic Lua scripts for cumulative OTP attempt limits (isolated mock-SMS side-channel, `HMAC-SHA256`, 120 s TTL, max 3 tries → `AUTH_LOCKED`) and single-use confirmation tokens (60 s TTL, `current_turn > staged_at_turn` anti-same-turn rule, `readback_sent == 1`), per-session HMAC bearer binding, IDOR stripping (personal tool schemas omit `cif_id`), single-pass O(N) EN/HI/Devanagari confirmation classifier with negation/veto guards, 3-point PII redaction (last-4 masking, spoken OTP/PIN/CVV scrubbing), and runtime admin kill-switches (`voice_enabled`, `card_writes_enabled`, `kb_strict_mode`).
* **Simulated Core Banking & Official Data (`backend/app/mock_bank/`, `data/`):** Explicitly tagged `SIMULATED_MOCK_BANK`. Compatible with the official `Inbound_Voice_Agent_Dummy_Data.xlsx` (`100` customers, `177` savings accounts including multi-account and duplicate-type profiles, `1,742` transactions, `0` orphans, all 6 account-to-debit-card tiers) and Alembic migrations `0001`–`0003` (15 tables). Supports single-account balance (with disambiguation), all-accounts balance breakdown, last 5 transactions (preserving pending tool across disambiguation), filtered transaction search (`CREDIT`/`DEBIT`, keyword, amount range, days), FD details and held-to-maturity Python `Decimal` projections (premature break requests explain policy honestly without returning full maturity), loan/EMI details, credit card summary, debit card status, temporary/permanent debit card block, temporary debit card unblock (permanent block is strictly one-way), `ECOM`/`POS`/`ATM` toggles, credit card block, relationship summary, and financial summary.
* **Hybrid Knowledge Base & 199 Official Rates (`backend/app/kb/`, `data/processed/rates_2026_04_23.json`):** Zero-dependency `.docx` ingestion for the 3 official KB documents indexed into PostgreSQL 16 `pgvector` (HNSW `1024-d`) + stopword-filtered OR `tsvector` RRF search (supports local `mock` embeddings for offline dev and `KB_EMBED_MODE=bedrock` for Amazon Titan Text Embeddings V2). All **199** rate and fee rows across all 7 pages of *Rates at a Glance (effective 23 April 2026)* are queried deterministically via SQL (`get_official_rate()` and `GET /api/v1/kb/rates`), accurately preserving `"up to X% p.a."` wording for loan rate ceilings and appending profile-eligibility disclaimers.
* **PostgreSQL-Only Immutable Audit, Escalation & Analytics (`backend/app/audit/`, `backend/app/escalation/`, `ADR-004`):** Database triggers block `UPDATE`/`DELETE`/`TRUNCATE` on `audit_events` and enforce contiguous `seq` + `SHA-256` hash-chain linkage. Live `/ws/supervisor` broadcasts 3-bullet warm-handoff packets to `CARDS_AND_FRAUD`, `LOANS_AND_EMI`, `CASA_OPS`, or `WEALTH_INSURANCE_MF`. Includes `GET /api/v1/audits/{id}/verify`, JSON/CSV export, simulated DPDP erasure, and friction analytics (`v_friction_unresolved_intents`).
* **Split-Screen Demo UI & AWS IaC (`frontend/`, `infra/terraform/`, `.github/workflows/ci.yml`):** React 18 + Vite 5 + Tailwind CSS 3 console proxied via Nginx, 51-resource Terraform stack locked to `ap-south-1` and compliant with AUreka Searce sandbox SCPs (no NAT Gateway, no IAM users/keys, no SSH port 22 — SSM only, IMDSv2, `cpu_credits = "standard"`, private RDS/Valkey, 7-day CloudWatch logs), and GitHub Actions CI.

## Verification, Benchmarks & Known Limitations
* **Automated Security & Unit Suite:** Run `pytest backend/tests` (Docker or the no-Docker WSL2 route) to execute unit tests, 20-case red-team security suite (`RT-01`–`RT-20`) plus regression tests on real Lua (`fakeredis[lua]`), and live PostgreSQL/Redis integration tests (including audit immutability triggers).
* **Offline Smoke Suite (`benchmarks/reports/latest.md`):** Author-written 30-scenario in-process deterministic fallback check (`10 en-IN / 10 hi-IN / 10 hinglish`) using `rates_2026_04_23.json` and a `CIF100001` mirror (excludes live AWS STT/TTS/Bedrock and network RTT).
* **Official 79-Pair Routing Audit (`benchmarks/reports/official_79_routing.md`):** Evaluates offline deterministic fallback routing across all 79 EN/HI pairs from `Test Cases.docx` (confirming `0` unmatched queries and `0` unsafe card-action stages on negated/status questions; does not substitute for live AWS speech + human grading).
* **Local Measurements (no AWS, no network, this prototype's offline mode):** `infra/scripts/load_smoke_test.py` with 12 concurrent sessions: 12/12 passed; per-turn backend latency p50 36-71 ms, p95 <= 79 ms over three runs (Linux, single process, PostgreSQL 16 + Redis on the same machine). 106 automated tests pass (unit, 20-case red-team on real Lua, live PostgreSQL/Redis integration). These figures cover the backend only: they exclude speech recognition, Bedrock and Polly time and network round trips.
* **Live AWS Measurements: NOT PERFORMED.** AWS credits had not been provisioned at submission time, so live Amazon Transcribe / Bedrock / Polly behaviour, real time-to-first-audio and manual voice grading are untested. The AWS code path and a 51-resource Terraform stack are implemented and documented but were not deployed or measured. Cost figures (~INR 8.65 per 3-minute call gross on-demand; ~USD 42.86 for a 15-day sandbox) are estimates, not measurements.
* **Documented Limitations:** Fields absent from the 30-column mock Excel (e.g., FD booking start date, credit card minimum amount due, hold/lien reasons, international/contactless sub-toggles, remaining lounge visits, EMI bounce/increase reasons, loan foreclosure quotes) are disclosed honestly rather than fabricated. Simulated OTP replaces live telecom SMS + SIP/DTMF masking.
```

## How to run (judges / reviewers)
No AWS account or Docker is needed for the offline demo: follow `docs/13_RUN_LOCAL_WSL_NO_DOCKER.md` (Windows 11 + WSL2, three helper scripts), or `docker compose` per the README. Open `http://localhost:5173` in Edge or Chrome, tick "Offline Mock Audio (dev)" and Start Call.
