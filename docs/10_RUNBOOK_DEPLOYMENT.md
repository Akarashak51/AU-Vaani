# 10 — Deployment, Operations & Incident Runbook

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-OPS-010` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Supported Targets** | Tier 0 (Local Docker Compose) & Tier 1/2 (AWS `ap-south-1` via Terraform) |
| **Related Docs** | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md), [09_AWS_INFRA_REQUEST.md](./09_AWS_INFRA_REQUEST.md) |

---

## 1. Prerequisites

* **Local Development (Windows 11 / Linux / macOS):** Docker Desktop (Compose v2), Python `3.12+`, Node.js `20 LTS+`, Git, `make` (or PowerShell equivalents).
* **AWS Deployment:** AWS CLI v2 (configured with IAM user + MFA — **never** root credentials), Terraform `1.9+`, AWS Session Manager plugin.
* **Official Data Files:** Placed inside `data/raw/` (gitignored): Excel workbook, 4 KB PDFs (*incl. Rates at a Glance effective 23 April 2026*), and 3 sample audio recordings (`Rec1`, `Rec2_Eng`, `Rec3_Eng_Hin`).

---

## 2. Environment Variables Reference (`.env.example`)

*(Never commit populated `.env` files. In AWS `ap-south-1`, secret values are loaded at boot from AWS Secrets Manager `au-vaani/*` via the IAM Task/Instance Role.)*

| Variable | Type | Default (Local) | Secret? | Description |
| :--- | :--- | :--- | :---: | :--- |
| `APP_ENV` | enum | `local` | No | `local` \| `staging` \| `production` |
| `INTEGRATION_MODE` | string | `SIMULATED_MOCK_BANK` | No | Injected into every response header & payload |
| `AWS_REGION` | string | `ap-south-1` | No | Primary AWS region (strictly Mumbai) |
| `DATABASE_URL` | URI | `postgresql+asyncpg://auv:auv@postgres:5432/au_vaani` | **Yes** | PostgreSQL 16 + `pgvector` DSN (`?ssl=require` on AWS) |
| `REDIS_URL` | URI | `redis://redis:6379/0` | **Yes** | Valkey/Redis DSN (`rediss://` on AWS) |
| `S3_ASSETS_BUCKET` | string | `""` | No | Private SSE-KMS bucket for KB/audio/audit archives |
| `SERVER_PEPPER_HEX` | hex-64 | *(dev random)* | **Yes** | Server-side pepper for OTP HMAC & account hashing |
| `WS_JWT_SECRET` | string | *(dev random)* | **Yes** | HMAC secret signing short-lived WebSocket tokens |
| `PROVIDER_STACK` | enum | `aws` | No | Strictly AWS-native voice pipeline (`Transcribe` + `Bedrock` + `Polly`) |
| `BEDROCK_MODEL_ID` | string | `in.anthropic.claude-haiku-4-5-20251001-v1:0` | No | Bedrock inference profile. Only IDs starting `in.` keep inference inside India (`/ready` → `inference_residency`). See doc 11 §3 |
| `BEDROCK_GUARDRAIL_ID` | string | `""` | No | Optional AWS Bedrock Guardrail identifier |
| `POLLY_VOICE_ID` | string | `Kajal` | No | Non-imitative bilingual neural voice (`ap-south-1`) |
| `USE_BEDROCK_LLM` | enum | `auto` | No | `auto` \| `true` \| `false` — enables Bedrock Converse tool calling (falls back in `auto` if no AWS creds) |
| `KB_EMBED_MODE` | enum | `mock` | No | `mock` (offline stopword-filtered vector) \| `bedrock` (Amazon Titan Text Embeddings V2 `1024-d`) |
| `DEMO_SUPERVISOR_TOKEN` | string | *(dev random)* | **Yes** | Bearer header protecting Supervisor & Audit APIs |
| `DEMO_ADMIN_TOKEN` | string | *(dev random)* | **Yes** | Bearer header protecting kill-switch `/admin/flags` |
| `MAX_CALL_DURATION_SEC` | int | `600` | No | Hard 10-minute session cap for spend safety |
| `VAD_SPEECH_THRESHOLD` | float | `0.65` | No | Silero VAD v5 probability threshold |
| `VAD_BARGE_IN_FRAMES` | int | `6` | No | Consecutive 32 ms frames (`192 ms`) to trigger barge-in |

---

## 3. Tier 0 — One-Command Local Docker Quickstart

```bash
# 1. Copy environment template & fill active AI provider key(s)
cp .env.example .env

# 2. Boot PostgreSQL 16 (pgvector), Redis 7, FastAPI backend & React frontend
docker compose up --build -d

# 3. Run Alembic schema migrations
docker compose exec backend alembic upgrade head

# 4a. (Before official bundle arrives) Generate & ingest temporary dev-only seed
docker compose exec backend python -m data.ingestion.run_all --dev-seed --reset --embed-mode mock

# 4b. (Once official HackerEarth bundle is in data/raw/) Replace with official approved data
docker compose exec backend python -m data.ingestion.run_all --reset

# 5. Verify exact row counts (100 customers, 1,742 txns) & rate parity
docker compose exec backend python -m data.ingestion.verify_all

# 6. Check health & readiness
curl -s http://localhost:8000/api/v1/ready

# 7. Run automated unit, integration & 20-case red-team tests
docker compose exec backend pytest tests/unit tests/integration tests/redteam -v

# 8. Open UI (localhost grants browser mic permissions without TLS)
# http://localhost:5173
```

---

## 4. Tier 1 — AWS `ap-south-1` Deployment (Terraform)

```bash
# 1. Bootstrap remote state bucket (one-time) or use local encrypted state for hackathon sprint
cd infra/terraform
terraform init
terraform fmt -check
terraform validate

# 2. Review plan (budget mode: enable_prod_ha = false)
terraform plan -var="region=ap-south-1" -var="alert_email=<OPS_EMAIL>" -out=tfplan

# 3. Provision VPC, KMS, Secrets Manager, S3, CloudFront, RDS, ElastiCache, EC2, CW, Budgets
terraform apply tfplan

# 4. Populate secret values in AWS Secrets Manager (never via CLI history in shared shells)
aws secretsmanager put-secret-value \
  --region ap-south-1 \
  --secret-id au-vaani/app-secrets \
  --secret-string file://secrets.local.json
rm -f secrets.local.json   # delete immediately after upload

# 5. Build, scan (Trivy) & push backend image to ECR
docker build -t au-vaani-backend:latest ./backend
trivy image --severity CRITICAL,HIGH --exit-code 1 au-vaani-backend:latest
# Tag & push to ECR output URI, then trigger rolling pull via SSM Session Manager

# 6. Build frontend bundle & deploy to private S3 bucket + invalidate CloudFront
cd ../../frontend && npm ci && npm run build
aws s3 sync dist/ s3://<UI_BUCKET_NAME> --delete --region ap-south-1
aws cloudfront create-invalidation --distribution-id <CF_DIST_ID> --paths "/*"

# 7. Run migrations, ETL seed & remote smoke test via SSM
aws ssm start-session --target <EC2_INSTANCE_ID> --region ap-south-1
```

**Cost-Saving Daily Start / Stop (Outside Active Testing & Jury Demos):**
```bash
# Pause EC2 & RDS overnight (ElastiCache stays minimal)
./infra/scripts/stop_env.sh ap-south-1

# Resume ~5 minutes before a demo session (re-verifies /api/v1/ready)
./infra/scripts/start_env.sh ap-south-1
```

---

## 5. Observability, Dashboards & CloudWatch Alarms

| Metric (CloudWatch Namespace: `AUVaani/Voice`) | Normal Band | Warning Alarm | Critical Alarm |
| :--- | :---: | :---: | :---: |
| `E2E_TTFA_ms` (p95) | `≤ 1,500 ms` | `> 1,800 ms` (5 min) | `> 2,500 ms` (5 min) |
| `ToolExecLatency_ms` (p95) | `≤ 80 ms` | `> 150 ms` (5 min) | `> 400 ms` (5 min) |
| `ProviderErrorRate` (STT/LLM/TTS) | `< 1%` | `> 3%` (5 min) | `> 10%` (2 min) |
| `RedisUnavailableCount` (Fail-Closed) | `0` | `≥ 1` | `≥ 3` (1 min) |
| `SecurityEvent_IDOR_Or_Injection` | `0` *(normal)* | `≥ 5` / 10 min | `≥ 20` / 10 min |
| `PIIRedactionPostGateHit` *(should never fire post-serializer)* | `0` | `≥ 1` (immediate) | `≥ 1` (immediate) |
| `AWS Budgets Spend` | `< $50` | `$50` (50%) / `$75` (75%) | `$90` (90%) |

---

## 6. Incident Response & Kill-Switch Playbooks

### Playbook P1-A: Upstream STT / TTS Outage
1. Confirm elevated `ProviderErrorRate` in CloudWatch.
2. Circuit breaker should auto-failover; to pin traffic immediately without redeploying:

    ```bash
    curl -X PATCH https://<domain>/api/v1/admin/flags \
     -H "Authorization: Bearer <DEMO_ADMIN_TOKEN>" \
     -H "Content-Type: application/json" \
     -d '{"active_provider": "aws"}'
    ```
3. Verify one test call completes end-to-end.

### Playbook P1-B: Suspected Incorrect Card Mutation or Logic Bug
1. Immediately disable all autonomous debit card writes while keeping read/KB/escalation alive:

    ```bash
    curl -X PATCH https://<domain>/api/v1/admin/flags \
     -H "Authorization: Bearer <DEMO_ADMIN_TOKEN>" \
     -H "Content-Type: application/json" \
     -d '{"card_writes_enabled": false}'
    ```
2. Query affected `interaction_id` via `GET /api/v1/audits/{id}` and verify hash integrity via `/verify`.
3. Inspect `action_receipts` table (`previous_state` vs. `new_state`), patch bug, add regression test, redeploy, and re-enable flag.

### Playbook P1-C: Suspected PII Leakage in Transcript or Logs
1. Trigger `{"voice_enabled": false}` if widespread; inspect offending regex pattern using `PIIRedactionPostGateHit` event timestamp.
2. Quarantine/rotate any exposed synthetic test log segment and patch `backend/app/security/redactor.py` with a permanent unit test.
3. *(In real banking production: escalate immediately to CISO / DPO to initiate CERT-In 6-hour & DPDP Data Protection Board breach-notification procedures.)*

### Playbook P2-A: Redis Disconnection (Fail-Closed Mode)
1. Confirm `GET /api/v1/ready` reports `redis: "down"`.
2. Verify personal reads/writes return `503 CONTROL_PLANE_UNAVAILABLE` (fail-closed — **never** bypass auth during an outage).
3. Check ElastiCache health/events in `ap-south-1` and Security Group port `6379` rules; restart pool/node if unhealthy.

### Playbook P2-B: Demo Database Reset (Between Jury Runs)
```bash
# Restores all 100 synthetic customers, debit card flags (ACTIVE/ECOM/POS/ATM) & 1,742 txns cleanly
docker compose exec backend python -m data.ingestion.run_all --reset-bank-only
```

---

## 7. Post-Hackathon Clean Teardown

After Final Round evaluation finishes and final audit archives/screenshots are exported locally:
1. Empty versioned S3 buckets (excluding any locked test objects, if governance override permitted).
2. Run `terraform destroy -var="region=ap-south-1" -var="alert_email=<OPS_EMAIL>"`.
3. Confirm **zero** lingering EC2, EBS, EIP, RDS, ElastiCache, NAT Gateway, or CloudFront resources in `ap-south-1` Billing & Cost Management.

## Addendum (v0.3.2): Startup secret validation

With `APP_ENV=staging` or `production` the backend refuses to start if `WS_JWT_SECRET`, `DEMO_ADMIN_TOKEN`, `DEMO_SUPERVISOR_TOKEN` still start with `change-me` or `SERVER_PEPPER_HEX` is the development default. Generate real values (e.g. `openssl rand -hex 32`) and store them in Secrets Manager.
