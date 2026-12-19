# 09 — Finale AWS Infrastructure & ChatGPT API Request Pack

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-INFRA-009` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Important Note** | AU Small Finance Bank provisions USD 100 AWS credits & ChatGPT API keys **only for Finale Round qualifiers**. Prototype Phase (Dec 10–20) runs on developer-managed infrastructure. |
| **Related Docs** | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [10_RUNBOOK_DEPLOYMENT.md](./10_RUNBOOK_DEPLOYMENT.md) |

---

## 1. Copy-Paste Support Desk Submission Template

*(Replace `<YOUR_REGISTERED_HACKEREARTH_EMAIL>` and adapt to any predefined column order issued by the HackerEarth / AUreka technical support desk.)*

```text
Subject: Advance Finale Infrastructure & API Requirement | Akarashak's Team | Track 3 (AU Vaani)

Hello AUreka Technical Support Team,

As requested in the Prototype Phase qualification email, please find below our advance infrastructure and API estimate for Akarashak's Team (should we qualify for the Finale Round):

- Team Name: Akarashak's Team
- Team Leader Name: Akarashak Mishra
- Registered HackerEarth Email: <YOUR_REGISTERED_HACKEREARTH_EMAIL>
- Problem Statement / Track: Track 3 — Multilingual Inbound Voice Agent Challenge (UC3)
- Project Name: AU Vaani
- Preferred AWS Region: ap-south-1 (Mumbai, India) — strict onshore data residency
- AWS Credits Requested: Within the USD 100 per-team allocation (estimated 15-day usage: ~$42.86)
- ChatGPT API Access Requested: Yes — optional LLM/voice adapter benchmark alongside AWS Bedrock (capped low budget, synthetic hackathon data only)

Required AWS Services (ap-south-1 Mumbai):
1. Compute: 1x EC2 t3.medium (2 vCPU, 4 GB RAM; on a Free-plan account use t3.small or c7i-flex.large instead — t3.medium is not Free-plan eligible; see doc 11) + 30 GB gp3 EBS (Dockerized FastAPI monolith + Silero VAD + Nginx TLS 1.3; automated nightly stop outside testing hours).
2. Relational + Vector DB: 1x RDS PostgreSQL 16 (db.t3.micro, Single-AZ, 20 GB gp3, encrypted via KMS) with pgvector extension for synthetic Customer_Master (100), Last_5_Transactions (1,742), Rates at a Glance (23 Apr 2026), and approved KB chunks.
3. Ephemeral State / Control Plane: 1x ElastiCache for Valkey/Redis (cache.t4g.micro, TLS enabled) for non-bypassable auth state machine, salted OTP hashes, single-use confirmation tokens, and active dialogue slots.
4. Audit & Escalation Store: hosted in the same RDS PostgreSQL instance (append-only hash-chained audit tables + warm-handoff queue; automated backups / PITR enabled) — no additional AWS service required.
5. Static UI & Storage: Amazon S3 (~5 GB, private, SSE-KMS) + Amazon CloudFront + ACM SSL certificate for React softphone & supervisor console + audit archives.
6. Security & Observability: AWS KMS (1 CMK), AWS Secrets Manager (3 secrets), Amazon ECR (2 container repos), Amazon CloudWatch (14-day retention), AWS Budgets alerts (25% / 50% / 75% / 90%).
7. AI Services (Onshore): Amazon Transcribe Streaming (hi-IN/en-IN), Amazon Polly Neural (Kajal), Amazon Bedrock (India inference profile + Guardrails) for ~400 test & live jury demo calls.

Cost & Security Guardrails:
- Deployment is fully automated via Terraform (ap-south-1) for reproducible spin-up (<15 min) and clean post-event teardown.
- Only approved synthetic hackathon data will be hosted; zero public DB IPs; SSH disabled (AWS SSM Session Manager only); IAM least-privilege roles without static keys.

Thank you,
Akarashak Mishra
Team Leader — Akarashak's Team
AUreka: Hackathon by AU Small Finance Bank
```

---

## 2. Verified AWS `ap-south-1` Cost & Sizing Breakdown (Tier 1 Budget Mode)

*(Indicative on-demand USD pricing in Mumbai `ap-south-1`; excludes applicable taxes. Actual credits may go even further with AWS Free Tier allowances and nightly stop scripts.)*

| AWS Service (`ap-south-1`) | Configuration / Tier | 24/7 Monthly (USD) | 15-Day Sprint (USD) | Notes |
| :--- | :--- | ---: | ---: | :--- |
| **Amazon EC2 + EBS** | `t3.medium` (2 vCPU, 4 GB RAM) + 30 GB `gp3` | `$33.25` | `$16.63` | Runs backend + Silero VAD + Nginx TLS 1.3 |
| **Amazon RDS PostgreSQL** | `db.t3.micro` Single-AZ (`pgvector`) + 20 GB `gp3` | `$15.17` | `$7.59` | Private subnet; also hosts audit trail + escalation queue (< 1 GB); avoids OpenSearch Serverless cost |
| **Amazon ElastiCache (Valkey)** | `cache.t4g.micro` (1 node, TLS + AUTH) | `$11.68` | `$5.84` | Private subnet; Auth FSM & atomic Lua tokens |
| **Amazon S3 + CloudFront + ACM** | ~5 GB Standard + < 10 GB egress + public ACM cert | `$0.80` | `$0.40` | Private S3 via OAC for React SPA + WORM archive |
| **KMS + Secrets + ECR + CW** | 1 CMK, 3 secrets, 2 repos, 14-day log retention | `$4.80` | `$2.40` | Envelope encryption, secret injection, metrics |
| **Transcribe + Polly + Bedrock** | ~400 test & live jury calls (~3 min avg) | `$10.00` | `$10.00` | In-region `ap-south-1` / `ap-south-2` inference |
| **Total Estimated Spend** | **AWS Budgets alerts: 25% / 50% / 75% / 90%** | **`$75.70`** | **`$42.86`** | **`$57.14` buffer remaining inside `$100` cap** |

### Why Certain Enterprise Components Are Toggleable (Off in Tier 1, Included in Terraform for Tier 2)
* **Managed NAT Gateway (`~$32.85/mo` idle):** Replaced in Tier 1 by placing only the hardened Nginx/EC2 node (no SSH, port `443` only) in `public-az-a` while keeping RDS & ElastiCache strictly in private subnets. Enabled via `enable_prod_ha = true` in Terraform.
* **Application Load Balancer + AWS WAF (`~$25–$30/mo` base):** Enabled via `enable_prod_ha = true` alongside ECS Fargate Multi-AZ auto-scaling for enterprise production readiness.
* **OpenSearch Serverless (`~$350+/mo` minimum OCU floor):** Replaced permanently by RDS PostgreSQL `pgvector` + `tsvector` hybrid search ([ADR-002](./adr/ADR-002-postgres-pgvector-and-sql-rates.md)), saving **`> $300/month`** with zero loss in retrieval quality on 4 KB PDFs.

---

## 3. Credit Protection Controls

1. **AWS Budgets Automated Alerts:** Email alerts at `$25` (25%), `$50` (50%), `$75` (75%), and `$90` (90%).
2. **Scheduled Stop/Start (`stop_env.sh`):** Stops EC2 and RDS overnight during non-demo periods (cutting compute/DB burn by **~50%** if active 12 hrs/day).
3. **App-Layer Spend Caps:** Max call length `10 min`, max LLM output `180 tokens/turn`, max `5` concurrent WS streams per IP, static cached audio for Turn-1 greetings and fallback apologies.
4. **CloudWatch Retention Cap:** Set to `14 days` on hot log groups (long-term audit JSONL archives flow to low-cost S3 Standard → Glacier Deep Archive).
