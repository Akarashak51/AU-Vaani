# AU Vaani — Multilingual Inbound Voice Banking Agent (`v1.1.2`)

> **Disclaimer:** Independent hackathon prototype built by **Akarashak's Team** (Team Leader: Akarashak Mishra) for **AUreka: Hackathon by AU Small Finance Bank** (Track 3 / UC3). Uses **simulated core banking APIs** (`SIMULATED_MOCK_BANK`) and approved synthetic data only. See [NOTICE.md](./NOTICE.md).

## What Works Today
* **AWS-Native Voice Pipeline (`backend/app/providers/`, `backend/app/voice/`):** Bidirectional `16 kHz int16` mono PCM WebSocket (`/ws/call/{session_id}`, 512-sample / 32 ms frames) with VAD barge-in (320 ms pre-roll, 192 ms sustained speech gate), clause-level streaming TTS chunker, circuit breakers, **Amazon Transcribe Streaming** (`en-IN`/`hi-IN`, installed via `[voice]` in Docker), **Amazon Bedrock Converse** tool calling (`in.anthropic.claude-haiku-4-5-20251001-v1:0`), **Amazon Polly Neural `Kajal`** (non-imitative bilingual TTS with LRU cache), and `ffmpeg` `.m4a` decoding for replaying the official sample recordings (`Rec1.m4a`, `Rec2_Eng.m4a`, `Rec3_Eng_Hin.m4a`).
* **Real Voice by Default:** The Softphone defaults to **live AWS speech** (`mockVoice = false`). An opt-in **Offline Mock Audio (dev)** toggle (`?mock=1`, `APP_ENV=local` only) is available when running without AWS credentials.
* **AI Reasoning + Transparent Fallback (`backend/app/dialogue/`):** `USE_BEDROCK_LLM=auto` runs a bounded 4-round **Amazon Bedrock Converse** tool-calling loop where every tool call executes through `PolicyGateway`. When AWS credentials are absent locally, it falls back to the deterministic multilingual fallback (`EN` / `hi-IN` Devanagari / `hinglish`) and explicitly reports `nlu_engine` (`"bedrock_converse"` vs. `"deterministic_fallback"`) on `/api/v1/ready` and every turn response.
* **Non-Bypassable Security & Control Plane (`backend/app/control_plane/`, `backend/app/security/`):** Server-side Redis/Valkey FSM (`UNVERIFIED → OTP_PENDING → AUTH_VERIFIED → ACTION_STAGED → CONFIRMED_EXECUTED`), atomic Lua scripts for cumulative OTP attempts (isolated mock-SMS side-channel, `HMAC-SHA256`, 120 s TTL, max 3 tries → `AUTH_LOCKED`) and single-use confirmation tokens (60 s TTL, anti-same-turn commit rule), per-session HMAC bearer binding, IDOR stripping, single-pass O(N) EN/HI/Devanagari confirmation classifier with negation/veto words, 3-point PII masking, and runtime admin kill-switches (`voice_enabled`, `card_writes_enabled`, `kb_strict_mode`).
* **Simulated Core Banking & Official Data (`backend/app/mock_bank/`, `data/`):** Alembic migrations `0001`–`0003` (15 tables, including `credit_cards.block_status` and nullable `action_receipts.card_id` + `credit_card_id`). Supports savings balance (single + disambiguation + all accounts separately), last 5 transactions (preserving pending tool across disambiguation), filtered transaction search (`CREDIT`/`DEBIT`, keyword, min/max/approx amount, days), FD details & held-to-maturity Python `Decimal` projection (premature break requests are explicitly answered without returning full maturity), loan/EMI summary, credit card summary, debit card status/block/unblock (temporary only; permanent is irreversible)/channel toggles (`ECOM`/`POS`/`ATM`), credit card block, relationship summary, and financial summary. All **199** official rate/fee rows from *Rates at a Glance (effective 23 April 2026)* live in `data/processed/rates_2026_04_23.json`.
* **PostgreSQL-Only Immutable Audit, Escalation & Analytics (`backend/app/audit/`, `backend/app/escalation/`, `ADR-004`):** Trigger-enforced append-only `audit_events` (`UPDATE`/`DELETE`/`TRUNCATE` blocked, contiguous `seq` and `SHA-256` chain enforced in PostgreSQL), live `/ws/supervisor` warm-handoff queue (`CARDS_AND_FRAUD`, `LOANS_AND_EMI`, `CASA_OPS`, `WEALTH_INSURANCE_MF`), `GET /api/v1/audits/{id}/verify`, JSON/CSV export, simulated DPDP erasure, and friction analytics (`v_friction_unresolved_intents`).
* **Hybrid Knowledge Base (`backend/app/kb/`):** `pgvector` HNSW + stopword-filtered OR `tsvector` RRF search over `.docx` KBs. Set `KB_EMBED_MODE=bedrock` (and re-run ingestion with `--embed-mode bedrock`) for Amazon Titan Text Embeddings V2 multilingual semantic search.
* **Split-Screen React UI (`frontend/`):** React 18 + Vite 5 + Tailwind CSS 3 served via Nginx on `http://localhost:5173`.
* **AWS `ap-south-1` Terraform IaC & CI (`infra/terraform/`, `.github/workflows/ci.yml`):** 51-resource Searce-sandbox SCP-compliant stack (no NAT Gateway, no IAM users/keys, no SSH port 22 — SSM only, IMDSv2, `cpu_credits = "standard"`, private KMS-encrypted RDS PostgreSQL 16 + ElastiCache Valkey TLS, S3 + CloudFront OAC, 7-day CloudWatch logs & latency alarms) + GitHub Actions CI.

> **No Docker? Use Windows + WSL2:** follow [docs/13_RUN_LOCAL_WSL_NO_DOCKER.md](docs/13_RUN_LOCAL_WSL_NO_DOCKER.md) (scripts: `scripts/wsl_setup.sh`, `wsl_start.sh`, `wsl_doctor.sh`).

## Quickstart (Windows 11 PowerShell)

```powershell
Copy-Item .env.example .env

# 1. Boot Postgres 16 + pgvector, Redis 7, FastAPI backend (:8000) & React/Nginx frontend (:5173)
.\scripts\dev.ps1 up
.\scripts\dev.ps1 migrate

# 2. Load official UC3 files from the Hackathon Final bundle (the data/raw folder is git-ignored):
#    - Copy Inbound_Voice_Agent_Dummy_Data.xlsx  ->  data\raw\
#    - Copy Assets_KB.docx, "CASA+TD KB.docx", "MF HI LI 3IN1 KB.docx"  ->  data\raw\kb\
#    - Copy Rec1.m4a, Rec2_Eng.m4a, Rec3_Eng_Hin.m4a  ->  data\raw\Recordings\  (ffmpeg decodes natively)
.\scripts\dev.ps1 seed-official
.\scripts\dev.ps1 verify

# 3. Run full test suite (unit + red-team with real Lua via fakeredis + live Postgres/Redis integration)
.\scripts\dev.ps1 test

# 4. Run offline smoke benchmark & official 79-pair routing check
.\scripts\dev.ps1 benchmark
python benchmarks\run_official_test_cases.py --docx "data\raw\Test Cases.docx"
```

* **Frontend UI:** `http://localhost:5173`
* **Swagger OpenAPI:** `http://localhost:8000/docs`
* **Readiness Probe:** `http://localhost:8000/api/v1/ready` (reports `data_mode`, `inference_residency`, `nlu_engine`, and `kb_embed_mode`)

## Enabling Live AWS Bedrock, Transcribe & Polly
Sign in via the AUreka IAM Identity Center SSO portal (`docs/12_HACKATHON_AWS_SANDBOX_GUIDE.md`) and pass your credentials to the backend (`AWS_PROFILE=au-team` or container IAM role on EC2 in `ap-south-1`). Ensure `USE_BEDROCK_LLM=auto` (or `true`) in `.env`. To use Titan Text Embeddings V2 for semantic KB recall across Hindi/Hinglish:
```powershell
docker compose exec backend python -m data.ingestion.run_all --reset --embed-mode bedrock
```

## Honest Testing & Scope Notes
* **Offline vs. Live:** `benchmarks/reports/latest.md` is an author-written 30-scenario **in-process deterministic smoke suite** (sub-millisecond latency excludes AWS STT/TTS/Bedrock, database, and network RTT). `benchmarks/reports/official_79_routing.md` audits deterministic fallback routing across all 79 EN/HI pairs from `Test Cases.docx` (checking tool routing and `0` unsafe card stages, not live speech WER or subjective answer quality).
* **Live Verification Required Before Demo Day:** Run live voice calls with AWS SSO/EC2 credentials active against `Rec1.m4a`, `Rec2_Eng.m4a`, and `Rec3_Eng_Hin.m4a`, and record actual end-to-end `metrics.turn` TTFA and manual grading scores.
