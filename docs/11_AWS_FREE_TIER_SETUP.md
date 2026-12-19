# 11 — Strictly AWS-Native Setup Guide (verified against AWS documentation, December 2026)

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-AWS-011` |
| **Version** | `1.1.2` (corrects `1.0.0`; see §7 for what changed and why) |
| **Date** | 2026-12-13 |
| **Primary Region** | `ap-south-1` (Mumbai) |
| **AI inference scope** | India-only **only** when `BEDROCK_MODEL_ID` starts with `in.` (routes between `ap-south-1` and `ap-south-2`) |
| **Default stack** | `PROVIDER_STACK=aws` — no non-AWS API keys |

> Run `./infra/scripts/verify_aws_setup.sh` after configuring the CLI. It checks every assumption below against **your** account (plan, eligible instance types, India inference profiles, Polly voice, Titan availability, Transcribe access).

---

## 1. What the Free plan actually gives you

* New accounts get **$100 in credits at sign-up** plus **up to $100 more** by completing five Explore AWS activities (EC2, RDS, Lambda, Bedrock, **AWS Budgets**) — up to **$200**.
* The **Free plan lasts up to 6 months or until credits run out, whichever is first**. It does not charge your card, but it **cannot be extended**: the account is closed when the plan ends, and you have **90 days to upgrade to a Paid plan and recover data**. (v1.0.0 said the account "pauses"; that was wrong.)
* You can **upgrade to the Paid plan at any time**; unused credits then still apply to eligible usage for up to 12 months from sign-up. On upgrade you can set a monthly spend limit (starting at $20).
* Creating or joining **AWS Organizations**, Control Tower, or joining the Partner Network upgrades the account automatically — avoid them until the demo is over.
* Free plan accounts are not eligible for other promotional credits (including AU Bank's finale credit) until upgraded.

## 2. Which services work on the Free plan — and which do not

Source: *Supported AWS services for Sign up for AWS (new)* (AWS Account Management reference).

| Service we use | Free plan | Notes |
| :--- | :---: | :--- |
| EC2, EBS, VPC, ELB | ✅ | Only these instance types are eligible: `t3.micro`, `t3.small`, `t4g.micro`, `t4g.small`, `c7i-flex.large`, `m7i-flex.large`. **`t3.medium` is NOT eligible.** |
| RDS for PostgreSQL | ✅ | Only `db.t3.micro` and `db.t4g.micro`; Single-AZ; no Aurora. |
| ElastiCache | ✅ | Node-based `cache.t4g.micro` works but **burns credits continuously** and cannot be stopped. |
| S3, CloudFront, ACM, KMS, Secrets Manager, Systems Manager, CloudWatch, Budgets, IAM | ✅ | |
| Amazon Bedrock | ✅ | Model access must still be enabled per model. |
| Amazon Polly | ✅ | Neural voice `Kajal` (`en-IN`, bilingual with Hindi). |
| **Amazon Transcribe** | ❌ **Paid plan only** | Streaming STT is the one hard blocker for a pure Free-plan account. |
| Amazon MemoryDB | ❌ Paid plan only | Not used. |

**Consequence:** the default `aws` voice pipeline needs the **Paid plan** (credits still apply, so out-of-pocket stays $0 until credits are exhausted). Everything built so far (control plane, dialogue, KB, bank, audit) runs on the Free plan or locally; only live speech-to-text needs the upgrade. The new-account documentation also states that multi-Region / cross-Region features are not supported for new-experience accounts, so confirm that the `in.` cross-Region inference profile actually invokes on your account (the verify script lists the profiles; run one test `converse` call). If it is blocked, create the account via **Sign up for AWS (advanced)** or upgrade.

## 3. Service mapping for `v0.4.x` (all `ap-south-1` unless stated)

| Layer | AWS service | Sizing | Purpose |
| :--- | :--- | :--- | :--- |
| Compute | EC2 (Docker + Nginx TLS) | **`t3.small`** (2 GiB) for dev/demo; **`c7i-flex.large`** (4 GiB) for the finale load test; `t3.medium` only on the Paid plan; `cpu_credits = standard` | FastAPI monolith + VAD |
| Database + vectors + audit | RDS PostgreSQL 16 + `pgvector` | `db.t4g.micro`, Single-AZ, 20 GB gp3, private subnet | 15 tables (bank, rates, KB vectors, audit, escalations — ADR-004) |
| Control-plane state | ElastiCache (Valkey/Redis) | `cache.t4g.micro`, TLS + AUTH, private subnet | Auth FSM, Lua scripts, rate limits |
| Frontend / assets | S3 (private, OAC) + CloudFront + ACM | ~5 GB | SPA, KB PDFs, audit archive |
| STT | Amazon Transcribe Streaming (**Paid plan**) | `hi-IN` / `en-IN`; multi-language identification (PCM only) | Streaming Hindi/English/Hinglish |
| LLM | Amazon Bedrock | **`in.anthropic.claude-haiku-4-5-20251001-v1:0`** — India geographic profile (default) | Intent, dialogue, RAG synthesis |
| TTS | Amazon Polly Neural | `Kajal` | Non-imitative synthetic voice |
| Embeddings | Bedrock Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`, 1024-d) | Offline indexing | Use `--embed-mode mock` until the verify script shows Titan V2 in your Region |
| Security / ops | IAM role (no static keys), KMS, Secrets Manager, SSM (no SSH), CloudWatch, Budgets | | |

### LLM residency — important correction
`in.amazon.nova-lite-v1:0` (the v1.0.0 default) is **not a documented India profile**. India geographic (`in.`) profiles are documented for Anthropic Claude (`in.anthropic.claude-haiku-4-5-20251001-v1:0`, `in.anthropic.claude-sonnet-5`, `in.anthropic.claude-opus-5`) and some other third-party models. Amazon Nova understanding models are reachable from Mumbai through **APAC** or **global** profiles, which may process outside India. The backend therefore reports `inference_residency` on `/api/v1/ready`: `INDIA_ONLY` when the model ID starts with `in.`, otherwise `NOT_GUARANTEED`. Pick a model deliberately:

| Option | Model ID | Residency | Relative cost |
| :--- | :--- | :--- | :--- |
| **Default** | `in.anthropic.claude-haiku-4-5-20251001-v1:0` | India only | Higher (Claude pricing) |
| Cheaper, not India-only | `apac.amazon.nova-lite-v1:0` | APAC regions | Lowest (`$0.06` / `$0.24` per 1M tokens) |

If you must keep "strictly onshore" in front of AU Bank reviewers, keep the default. The exact profile string for Haiku 4.5 is taken from the AWS launch post; confirm it with `list-inference-profiles` (the verify script does this).

## 4. Four credit-burn traps

1. **No NAT Gateway** (about $33/month plus an Elastic IP): EC2 sits in a public subnet (443 only, SSH disabled, SSM Session Manager) and reaches RDS and ElastiCache in private subnets.
2. **One public IPv4 address only** (about $3.65/month each): RDS and ElastiCache are `publicly_accessible = false`.
3. **`cpu_credits = standard`** on burstable instances so a runaway loop cannot add burst surcharges.
4. **Stopped ≠ free.** A stopped RDS instance restarts automatically after 7 days. **ElastiCache cannot be stopped** and keeps billing; delete it between demo weeks (it only holds ephemeral state). Stopping EC2/RDS therefore stretches credits, but not by a fixed "2×".

## 5. Commands (after configuring an IAM user with MFA)

```powershell
# 1. Plan, credits and usage (Free Tier API lives in us-east-1)
.\infra\scripts\check_aws_credits.ps1

# 2. Create the $50 guard budget FIRST (also earns the "Budgets" +$20 activity credit)
#    Replace YOUR_ACCOUNT_ID, and YOUR_EMAIL@example.com inside infra/aws/notifications.json
aws budgets create-budget `
  --account-id YOUR_ACCOUNT_ID `
  --budget file://infra/aws/budget.json `
  --notifications-with-subscribers file://infra/aws/notifications.json
```

```bash
# 3. Verify every assumption in this document against your own account (read-only)
./infra/scripts/verify_aws_setup.sh ap-south-1

# 4. Stop / start compute outside demo hours
./infra/scripts/stop_env.sh  <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> ap-south-1
./infra/scripts/start_env.sh <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> ap-south-1
```

## 6. Minimal IAM policy for the instance role

Scope Bedrock to the India profile and the underlying foundation models in both Regions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": [
        "arn:aws:bedrock:ap-south-1::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0",
        "arn:aws:bedrock:ap-south-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0",
        "arn:aws:bedrock:ap-south-1:${ACCOUNT_ID}:inference-profile/in.anthropic.claude-haiku-4-5-20251001-v1:0"
      ] },
    { "Effect": "Allow", "Action": ["transcribe:StartStreamTranscription"], "Resource": "*" },
    { "Effect": "Allow", "Action": ["polly:SynthesizeSpeech"], "Resource": "*" },
    { "Effect": "Allow", "Action": ["secretsmanager:GetSecretValue"], "Resource": "arn:aws:secretsmanager:ap-south-1:${ACCOUNT_ID}:secret:au-vaani/*" }
  ]
}
```

## 7. Changes from v1.0.0 (verification log, 2026-12-13)

| v1.0.0 claim | Finding | Fix |
| :--- | :--- | :--- |
| `t3.medium` is the default compute | Not Free-plan eligible | `t3.small` / `c7i-flex.large` |
| Everything runs on the Free plan | Amazon Transcribe is Paid-plan only | Documented upgrade path; credits still apply |
| `in.amazon.nova-lite-v1:0` is an India profile | No such documented profile; Nova is APAC/global from Mumbai | Default is the documented `in.anthropic.…haiku-4-5…` profile; `/ready` reports residency |
| Plan "pauses/suspends" at the end | Account closes; 90 days to upgrade and recover | Corrected §1 |
| `aws freetier …` used the default Region | Free Tier API is `us-east-1` only | `--region us-east-1` |
| Stopping RDS/EC2 "stretches credits ~2×" | ElastiCache cannot be stopped | Delete the cache between demo weeks |
| 5th Explore activity "Lambda or DynamoDB/Amplify" | The five activities are EC2, RDS, Lambda, Bedrock, Budgets | Corrected §1 |
