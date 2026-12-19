# 02 — High-Level Design (HLD) & AWS Production Architecture

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-HLD-002` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Primary AWS Region** | `ap-south-1` (Mumbai, India) |
| **DR / Bedrock Cross-Region Scope** | `ap-south-2` (Hyderabad, India) — Strictly Onshore |
| **Related Docs** | [01_PRD.md](./01_PRD.md), [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md), [ADR-001](./adr/ADR-001-pluggable-voice-pipeline.md), [ADR-002](./adr/ADR-002-postgres-pgvector-and-sql-rates.md), [ADR-003](./adr/ADR-003-redis-fsm-non-bypassable-control-plane.md) |

---

## 1. Architectural Principles

1. **Four-Zone Strict Isolation:** Separate *Voice I/O* (Zone 1), *Dialogue & Hybrid KB* (Zone 2), *Deterministic Security & Policy Control Plane* (Zone 3), and *Simulated Core Banking & Audit Operations* (Zone 4). Zone 2 communicates with Zone 4 **exclusively** through Zone 3.
2. **Modular Monolith over Premature Microservices:** For a 9-day sprint with strict voice latency (`≤ 1,200 ms`), all backend modules run as clean, decoupled Python packages inside a single async FastAPI container—eliminating inter-service HTTP hops (`~15–40 ms` saved per call) while remaining trivially splittable later.
3. **Fail-Closed Banking Controls:** If Redis (state/auth store) is unreachable, personal reads and card mutations fail closed (`503 SERVICE_UNAVAILABLE`). Public KB Q&A and emergency human escalation cues continue with degraded-mode telemetry.
4. **Provider-Agnostic AI Adapters:** Abstract STT, LLM, and TTS behind async Python protocols (`STTProvider`, `LLMProvider`, `TTSProvider`) so `AWS`, `Sarvam`, and `OpenAI` can be swapped via configuration and benchmarked on identical audio inputs.
5. **Single Codebase, Three Deployment Tiers:**
   * *Tier 0 — Local Dev (`$0`):* Docker Compose (`FastAPI`, `React/Vite`, `PostgreSQL 16 + pgvector`, `Redis 7`; audit trail, escalation queue and reporting all in the same PostgreSQL).
   * *Tier 1 — Prototype / Finale Budget Mode (`~$42.86 / 15-day sprint`, fits `$100` credit):* AWS `ap-south-1` with S3 + CloudFront SPA, EC2 `t3.medium` (Docker + Nginx TLS 1.3), RDS PostgreSQL `db.t3.micro`, ElastiCache Valkey `cache.t4g.micro`, S3 WORM-ready audit archive, KMS, Secrets Manager, CloudWatch, and AWS Budgets.
   * *Tier 2 — Enterprise Production Blueprint (Terraform-included, toggleable):* Route 53 + CloudFront + AWS WAF → Multi-AZ ALB → ECS Fargate Auto-Scaling Service in Private Subnets → Multi-AZ RDS PostgreSQL + Read Replica → ElastiCache Valkey Cluster Mode Enabled → cross-region RDS read replica in `ap-south-2` for DR → Amazon Connect / SIP Media Applications for live PSTN telephony.

---

## 2. AWS `ap-south-1` System Topology

```mermaid
flowchart LR
    subgraph Clients["External Clients (HTTPS / WSS Only)"]
        C1["Caller Softphone UI<br/>(AudioWorklet 16kHz PCM)"]
        C2["Supervisor & Audit Console<br/>(Live WS Telemetry)"]
    end

    subgraph Edge["AWS Edge Layer"]
        CF["Amazon CloudFront<br/>+ ACM TLS 1.3<br/>(+ Optional AWS WAF)"]
        S3UI["Amazon S3 (Private via OAC)<br/>React + Vite Static Bundle"]
    end

    subgraph VPC["VPC 10.0.0.0/16 — ap-south-1 (Mumbai, 2 AZs)"]
        subgraph PubSub["Public Subnets (AZ-a, AZ-b)"]
            PROXY["Nginx TLS 1.3 Proxy<br/>(Prod: Application Load Balancer)"]
        end

        subgraph AppSub["Application Layer — FastAPI Modular Monolith (Docker, UID 1001)"]
            Z1["Zone 1: Voice Gateway<br/>WS Stream + Silero VAD + Barge-In"]
            Z2["Zone 2: Dialogue & Hybrid KB<br/>Slots + Disambiguation + RRF RAG + SQL Rates"]
            Z3["Zone 3: Policy Control Plane<br/>Auth FSM + 2-Step Lock + PII Masker"]
            Z4["Zone 4: Mock Bank, Escalation & Audit<br/>Simulated CBS Adapter + Hash-Chain Emitter"]
            Z1 <--> Z2
            Z2 <--> Z3
            Z3 <--> Z4
        end

        subgraph DataSub["Private Data Subnets (No Public IP / No IGW Route)"]
            REDIS[("ElastiCache Valkey/Redis<br/>Auth FSM, OTP HMAC,<br/>Action Tokens, Active Slots")]
            RDS[("RDS PostgreSQL 16<br/>+ pgvector (HNSW)<br/>100 Customers, 1,742 Txns,<br/>Apr'26 Rates, KB Chunks")]
        end
    end

    subgraph AWSServ["AWS Managed Security, Audit & AI Services (ap-south-1)"]
        DDB[("RDS PostgreSQL (audit_events,<br/>escalations, daily_metrics)<br/>append-only hash-chained audit")]
        S3ARC[("Amazon S3 (SSE-KMS)<br/>KB PDFs, Test Audio,<br/>WORM Audit Archive")]
        KMS["AWS KMS (CMK)<br/>+ Secrets Manager"]
        CW["Amazon CloudWatch<br/>Logs, EMF Metrics & Budgets"]
        AI["AI Adapters (Config Switch)<br/>AWS: Transcribe + Bedrock IN + Polly<br/>Alt: Sarvam STT/Bulbul | OpenAI"]
    end

    C1 --> CF
    C2 --> CF
    CF --> S3UI
    CF -->|"/api/* & /ws/*"| PROXY
    PROXY -->|":8000"| Z1
    PROXY -->|"/api/* & /ws/supervisor"| Z4
    Z3 <-->|"TLS :6379"| REDIS
    Z4 <-->|"TLS :5432"| RDS
    Z2 -.->|"Read-Only KB/Rates TLS :5432"| RDS
    Z4 --> DDB
    Z4 --> S3ARC
    Z1 <--> AI
    Z2 <--> AI
    AppSub -.->|"IAM Task Role"| KMS
    AppSub -.-> CW
```

### Network & Security Group Matrix (VPC `10.0.0.0/16`)

| Subnet / Tier | CIDR | Public IP? | Security Group Inbound | Security Group Outbound |
| :--- | :--- | :---: | :--- | :--- |
| `public-az-a` | `10.0.1.0/24` | Yes | `443/TCP` from `0.0.0.0/0` (or CloudFront managed prefix list); `22/TCP` disabled (use **AWS SSM Session Manager**) | `:8000` to `app-sg`; `443/TCP` to VPC endpoints / AWS APIs |
| `public-az-b` | `10.0.2.0/24` | Yes | Reserved for Multi-AZ ALB failover | `:8000` to `app-sg` |
| `private-data-az-a` | `10.0.11.0/24` | **No** | RDS: `5432/TCP` from `app-sg` only; Redis: `6379/TCP` from `app-sg` only | Deny all unsolicited internet egress |
| `private-data-az-b` | `10.0.12.0/24` | **No** | RDS subnet group / Multi-AZ standby (`5432/TCP` from `app-sg`) | Deny all unsolicited internet egress |

> **NAT Gateway Cost Note:** A single managed NAT Gateway in `ap-south-1` costs `~$32.85/month` (`$0.045/hr` idle) before data processing. In **Tier 1 (USD 100 Budget Mode)**, the hardened EC2 app container resides in `public-az-a` with SSH disabled (SSM only), only port `443` exposed via Nginx TLS 1.3, and both RDS & ElastiCache locked inside **private subnets with zero public IP**. In **Tier 2 (Enterprise Prod Terraform toggle)**, ECS Fargate moves into private subnets behind an ALB + NAT Gateway + Gateway/Interface VPC Endpoints (`S3`, `Bedrock`, `Secrets Manager`).

---

## 3. Core Runtime Sequence Flows

### 3.1 Controlled Card Action with Mid-Sentence Correction & 2-Step Confirmation

```mermaid
sequenceDiagram
    actor Caller
    participant UI as Softphone UI
    participant VAD as Voice Gateway (VAD)
    participant AI as Dialogue + LLM
    participant PG as Policy Gateway (Redis)
    participant DB as Mock Bank (PostgreSQL)
    participant AUD as Audit Logger (PostgreSQL)

    Caller->>UI: "Debit card block karo... nahi, sirf ECOM band karo"
    UI->>VAD: 16kHz PCM frames (32ms / 1024B)
    VAD->>AI: Final transcript (mid-sentence correction parsed)
    AI->>PG: execute(session, "stage_card_channel_toggle", {channel:"ECOM", enabled:false})
    PG->>PG: Check Redis state == AUTH_VERIFIED & verify card ownership (IDOR)
    PG->>PG: Generate single-use confirm_token (TTL 60s), state -> ACTION_STAGED
    PG->>AUD: Append hashed event (ACTION_STAGED, card="XXXX9104")
    PG-->>AI: {staged:true, card_tier:"Visa Gold", last4:"9104", readback_required:true}
    AI-->>VAD: "Confirm kijiye: kya main aapke Visa Gold debit card ending 9104 par ECOM band kar doon?"
    VAD-->>UI: Stream TTS audio chunks
    Caller->>UI: "Haan, band kar do"
    UI->>VAD: PCM frames
    VAD->>AI: Final transcript (explicit_confirm = true)
    AI->>PG: execute(session, "commit_staged_action", {confirm_token, caller_utterance_id})
    PG->>PG: Atomic Lua script: verify state==ACTION_STAGED, token matches, consume token
    PG->>DB: BEGIN; SELECT ... FOR UPDATE; UPDATE debit_cards SET ecom_enabled=false; INSERT action_receipts; COMMIT;
    DB-->>PG: {receipt_id:"AUV-TXN-849201", ecom_enabled:false, integration_mode:"SIMULATED_MOCK_BANK"}
    PG->>PG: state -> CONFIRMED_EXECUTED (returns to AUTH_VERIFIED for next request)
    PG->>AUD: Append hashed event (ACTION_COMMITTED, ref="AUV-TXN-849201")
    PG-->>AI: Verified receipt (masked)
    AI-->>VAD: "Done! Aapke Visa Gold card ending 9104 par ECOM band ho gaya hai. Reference number AUV-TXN-849201."
```

### 3.2 Full-Duplex Barge-In Cancellation Flow

1. Assistant is actively streaming TTS audio chunk `k` of `N` for `turn_id = T`.
2. Client `AudioWorklet` keeps streaming caller microphone frames (browser hardware echo cancellation `echoCancellation: true`, `noiseSuppression: true`, `autoGainControl: true` prevents speaker feedback loops).
3. Server-side `Silero VAD v5` detects speech probability `≥ 0.65` for `6` consecutive 32 ms frames (`192 ms` sustained speech — rejecting transient coughs/clicks).
4. Voice Gateway **atomically**:
   * Cancels the active `asyncio.Task` for LLM token generation and TTS streaming (`generation_id` incremented so stale in-flight chunks are dropped).
   * Pushes `{"type": "barge_in", "canceled_turn_id": T, "ts": "..."}` to the Softphone UI, which flushes its Web Audio playback ring buffer immediately (`< 30 ms`).
   * Marks turn `T` in conversation memory with `[interrupted by caller after ~X% spoken]` using the client-reported playback offset.
   * Forwards the caller's buffered pre-roll audio (`10` frames = `320 ms` kept in a ring buffer before the trigger point) plus ongoing frames to STT so the **first syllable** of the interruption is never clipped.

---

## 4. Failure Modes, Degradation & Circuit Breakers

| Failure Scenario | Detection Mechanism | Automated Fallback Behavior | Security Impact |
| :--- | :--- | :--- | :--- |
| **Primary STT/TTS outage or `> 3 s` timeout** | Per-stream timeout + circuit breaker (3 failures in 60 s opens for 30 s) | Switch new turn automatically to secondary configured adapter (`sarvam` ↔ `aws`); if both fail, play pre-cached bilingual apology WAV from local disk & offer warm escalation. | None |
| **LLM timeout or malformed tool JSON** | Strict Pydantic + JSON Schema validation; 1 automatic retry with error hint | Do **not** execute tool; ask caller to repeat once; on 2nd failure trigger warm transfer to `CASA_OPS`. | Fail-safe (no partial write) |
| **Redis unreachable** | Connection timeout `300 ms` | **Fail CLOSED:** immediately reject all `PERSONAL_READ`, `SENSITIVE_STAGE`, and `SENSITIVE_COMMIT` calls with `503`. Allow generic KB answers & escalation banner. | High-integrity (zero unauth leak) |
| **PostgreSQL write error during card block** | DB exception / transaction rollback | Keep state at `AUTH_VERIFIED`, invalidate consumed token, emit `ACTION_FAILED` audit event, tell caller *"Aapka card abhi update nahi ho paya"* and escalate to `CARDS_AND_FRAUD`. **Never** claim success. | Zero false confirmation |
| **PostgreSQL audit write failure** | DB exception / timeout (2 retries with exponential backoff) | For `SENSITIVE_COMMIT`, the card mutation, `action_receipts` row and its `audit_events` row commit in **one transaction** — if the audit insert fails the action rolls back and is never claimed (fail closed). For non-mutating events, spool a signed JSONL record to a durable local disk queue + emit a high-severity CloudWatch alarm; a replay worker drains it in `seq` order once Postgres recovers (DB triggers reject any chain break). | Zero audit record loss |
| **WebSocket drop mid-call** | Heartbeat ping/pong miss (`15 s`) | Preserve Redis session for `120 s` reconnection window (`session_resume_token`), **except** immediately expire any `ACTION_STAGED` token so a reconnect can never silently commit a card block. | Safe reconnect |

---

## 5. End-to-End Latency Budget (Verified Sum)

Designed to keep **Time-to-First-Audio (TTFA)** below `1,200 ms` median (realistic accounting including true VAD pause detection and Mumbai network RTT):

| Pipeline Stage | KB / Chat Turn (ms) | Authenticated Tool Turn (ms) | Optimization Technique |
| :--- | :---: | :---: | :--- |
| Client capture + packetization + RTT/2 (Mumbai) | 60 | 60 | 32 ms raw PCM frames over persistent WSS |
| Silero VAD v5 end-of-speech confirmation | 200 | 200 | Adaptive silence window (200 ms normal; frame inference itself is ~2 ms) |
| Streaming STT finalization lag | 180 | 180 | Incremental partial decoding while user is still speaking |
| LLM TTFT (first spoken clause) | 320 | 320 | Compact system prompt, prompt caching, streaming tokens |
| Policy Gateway + Redis FSM + PostgreSQL tool | 0 *(cached/fast)* | 60 | In-VPC single-AZ `ap-south-1` pooled async connections (`asyncpg` + `redis.asyncio`) |
| Clause chunker + Streaming TTS TTFB | 240 | 240 | Flush TTS on first phrase boundary (`।`, `.`, `?`, `!`, or `,` ≥ 8 words) |
| RTT/2 + client playback jitter buffer | 50 | 50 | Streaming AudioWorklet queue starts on first 2 decoded frames |
| **Total Expected Median TTFA** | **1,050 ms** | **1,110 ms** | **Target Ceiling: Median ≤ 1,200 ms \| p95 ≤ 1,800 ms** |

---

## 6. Indicative Variable AI Unit Economics (Per Call)

> **Transparency Note:** Planning figures below use published pay-as-you-go rates (excl. GST & fixed AWS hosting) assuming a standard **3-minute inbound call** where the agent speaks **~1,500 characters** (~250–280 words). Actual measured token/character consumption is emitted per call and reported in `benchmarks/reports/latest.md`.

| Voice Stack Option | STT (3 min) | LLM (~6k in / 1k out) | TTS (1,500 chars) | Est. Cost / 3-Min Call | Est. Cost / 4-Min Call | Data Residency |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Hybrid Indic (`Sarvam STT + LLM + Bulbul V4 Flash`)** | `3 × ₹0.49 = ₹1.47` | `~₹0.15` | `1.5 × ₹2.00 = ₹3.00` | **`~₹4.62`** | **`~₹6.16`** | India API + AWS `ap-south-1` core |
| **AWS-Native Onshore (`Transcribe + Bedrock IN + Polly Neural Kajal`)** | Per-sec streaming *(~$0.024/min gross)* | Bedrock `IN` compact model | `$16 / 1M chars` *(~₹2.00; 1M/mo free yr 1)* | **`~₹8.00 – ₹10.00`** *(gross)* | **`~₹10.65 – ₹13.30`** *(gross)* | **100% AWS India (`ap-south-1`/`2`)** |
| **OpenAI Speech-to-Speech (`gpt-live-1.1`, Finale optional)** | Bundled (`$0.05/min` active) | Bundled | Bundled | **`~$0.15 (~₹12.60)`** | **`~$0.20 (~₹16.80)`** | External US/global endpoint (synthetic only) |
| **Reference: Human Assisted Bank Call (Indicative)** | — | — | — | `~₹35 – ₹60` *(industry est.)* | `~₹45 – ₹80` | Onshore call center |

**Key Insight:** TTS accounts for **~65%** of the Hybrid Indic call cost (`₹3.00 / ₹4.62`). Enforcing concise 2–3 sentence spoken answers (`FR-17`) and caching static audio clips (DPDP greeting, hold cue, apology fallback) simultaneously improves caller satisfaction **and** cuts variable TTS cost by an estimated 15–25%.

---

## 7. Telephony Integration Path (Post-Hackathon Production)

In live AU Small Finance Bank production, Browser Softphone WebSockets are swapped at **Zone 1's transport adapter** with zero changes to Zones 2–4:

* **PSTN Ingress:** Existing toll-free helpline SIP trunk → **Amazon Connect** (Mumbai `ap-south-1`) or **Amazon Chime SDK SIP Media Application** → real-time audio fork (`Kinesis Video Streams` / bidirectional Media Streams WebSocket) into ECS Fargate.
* **DTMF OTP/PIN Masking:** In telephony mode, callers enter OTP/TPIN on their phone keypad with **PCI-DSS/NPCI DTMF tone suppression** so audio digits never enter STT or call recordings.
* **Warm CTI Transfer:** The JSON handoff packet in Zone 4 maps directly to Amazon Connect **Contact Attributes**, popping the identical 3-bullet context card inside the live contact-center agent's CCP workspace.
