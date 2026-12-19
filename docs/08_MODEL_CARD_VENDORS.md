# 08 — AI Model Card, Vendor Register & Benchmark Governance

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-MOD-008` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **System Name** | AU Vaani Conversational Voice Banking System (`v1.0-prototype`) |
| **Related Docs** | [01_PRD.md](./01_PRD.md), [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [07_COMPLIANCE_RBI_DPDP.md](./07_COMPLIANCE_RBI_DPDP.md), [ADR-001](./adr/ADR-001-pluggable-voice-pipeline.md) |

---

## 1. AI Model Card — AU Vaani

### 1.1 Model & System Overview
AU Vaani is a **composite, tool-augmented voice orchestration system** (not a single fine-tuned base model). It combines local CPU Voice Activity Detection (`Silero VAD v5`), pluggable streaming STT, a function-calling LLM wrapped in a hybrid retrieval layer (`pgvector` + SQL), a deterministic non-bypassable Redis/FastAPI Policy Gateway, and pluggable non-imitative streaming TTS.

### 1.2 Intended Use & Users
* **Primary Use:** Inbound retail banking informational Q&A, approved product recommendation, authenticated customer-specific read lookups, two-step confirmed debit card controls (temporary/permanent block and ECOM/POS/ATM toggles), and contextual warm human escalation using approved synthetic AUreka UC3 datasets.
* **Supported Languages:** English (`en-IN`), Hindi (`hi-IN`), and Hinglish (intra-sentence Hindi-English code-mixed speech), with extensible adapter support for additional Indian languages.
* **Voice Identity Declaration:** Uses exclusively licensed, non-imitative synthetic preset voices. Does **not** clone, mimic, or impersonate any real human speaker.

### 1.3 Out-of-Scope & Prohibited Uses
* Live real-money customer transactions, fund transfers (UPI/IMPS/NEFT/RTGS), or production CBS mutations without formal bank audit, PCI-DSS telephony DTMF masking, and RBI/DPDP legal clearance.
* Automated credit underwriting, loan approval/rejection decisions, or personalized regulated investment/tax/insurance advice.
* Speaker identification, biometric authentication, covert emotion profiling beyond session-level frustration routing, or training/fine-tuning on caller PII.

### 1.4 Known Limitations, Failure Modes & Fairness Risks
* **Heavy Acoustic Crosstalk & Extreme Noise:** Multi-speaker overlapping speech (e.g., loud transit or market background) can trigger false VAD barge-ins or degraded STT transcripts → mitigated via 6-frame sustained speech gating (`192 ms`), browser WebRTC noise suppression, and 2-retry human escalation.
* **Regional Accents & Low-Resource Rural Idioms:** Colloquial banking phrases outside standard Delhi/Mumbai Hinglish or Devanagari Hindi may show higher Word Error Rate (WER) → mitigated via custom banking vocabulary biasing (AU product names: `BSBDA`, `Vikaas`, `Royale`, `ECOM`, `POS`, `CIF`) and clarifying questions instead of silent guessing.
* **Homophones & Digit Confusion:** Spoken Hindi numbers (e.g., *unnis* 19 vs. *untis* 29, *chalis* 40 vs. *chhatis* 36, or rapid 4-digit card suffixes) can be misheard → mitigated by normalizing digits, displaying transcripts visually in the softphone, and mandatory spoken read-back before any sensitive write.
* **Script Mixing in Romanized vs. Devanagari Hindi:** Bilingual STT outputs may alternate scripts turn-to-turn (`"haan"` vs. `"हाँ"`) → mitigated by supporting both Romanized and Devanagari tokens in the deterministic confirmation whitelist and veto list ([03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md)).
* **No FD Start Date in Mock Sheet `[VERIFY-STEP-2]`:** If `Customer_Master` lacks an FD booking date, maturity payout projections compute forward from the reference balance date and explicitly state that assumption aloud.
* **Simulated Auth vs. Telecom Auth:** Browser isolated OTP demonstrates the exact zero-AI-exposure architectural boundary but does not substitute for live carrier SMS + SIP DTMF masking in production.

### 1.5 Human Oversight & Kill-Switch Controls
* Mandatory warm human transfer on explicit request, fraud/dispute/KYC/account-closure intents, `AUTH_LOCKED` (3 invalid OTPs), 2 consecutive low-confidence turns, or frustration threshold.
* Four instant runtime kill-switches stored in Redis (`auv:v1:flags`): `voice_enabled`, `card_writes_enabled`, `active_provider`, `kb_strict_mode`.

---

## 2. Third-Party AI & Cloud Vendor Dependency Register

| Component | Vendor / Project | Model / Tier | Hosting Region | Data Retention / Training Posture | Role in AU Vaani | Fallback / Exit Path |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **VAD** | Silero Team (MIT License) | `Silero VAD v5` (ONNX/CPU) | Local inside `ap-south-1` container | Zero external network egress | Frame-level speech & barge-in detection | WebRTC energy VAD fallback |
| **STT (AWS)** | Amazon Web Services | Amazon Transcribe Streaming (`en-IN` / `hi-IN`) | `ap-south-1` (Mumbai) | Apply AWS Org AI services opt-out | Primary strictly-onshore streaming STT | Switch `active_provider=sarvam` |
| **STT (Indic)** | Sarvam AI | Streaming Indic STT (`Saaras` family) | India API *(synthetic data only)* | Zero real PII sent; commercial DPA required for prod | High-accuracy Hinglish / code-mix STT track | Switch `active_provider=aws` |
| **LLM (AWS)** | Amazon Web Services | Amazon Bedrock `IN` inference profile + Guardrails | `ap-south-1` ↔ `ap-south-2` | Zero data retention for training by default | Intent, dialogue, RAG synthesis & tool calls | Switch to secondary Bedrock/Sarvam/OpenAI model |
| **LLM (Alt)** | Sarvam AI | Compact / `Sarvam-105B` *(optional bench)* | India API *(synthetic data only)* | Commercial DPA required for prod | Cost/Indic phrasing benchmark comparison | Bedrock `IN` adapter |
| **LLM / Voice (Finale)** | OpenAI *(optional if key issued)* | ChatGPT API / Realtime adapter | External global *(synthetic only)* | API zero-training default; not for real India PII without residency | Finale comparison if AU Bank provisions key | Bedrock `IN` / Sarvam adapters |
| **TTS (AWS)** | Amazon Web Services | Amazon Polly Neural `Kajal` (bilingual) | `ap-south-1` (Mumbai) | Apply AWS Org AI services opt-out | Strictly-onshore non-imitative TTS | Switch `active_provider=sarvam` |
| **TTS (Indic)** | Sarvam AI | `Bulbul V4 Flash` (streaming preset voice) | India API *(synthetic data only)* | Non-imitative stock preset; zero real PII | Low-latency natural Hinglish TTS track | Switch `active_provider=aws` |
| **Embeddings** | Amazon Web Services / OSS | Amazon Titan Text Embeddings V2 (`1024-d`) *(or local `bge-m3`)* | `ap-south-1` / local | Zero training retention | Offline KB chunk indexing & query embedding | Re-index `kb_chunks` (~30 s script) |
| **Core Infra** | Amazon Web Services | EC2/ECS, RDS PG, ElastiCache, S3, CloudFront, KMS | `ap-south-1` (Mumbai) | Customer-owned VPC & KMS CMK | Application hosting, persistence, audit | Standard Docker + Terraform (cloud-portable) |

---

## 3. Reproducible 30-Scenario Benchmark Specification

Directly satisfies UC3 Section 5 (*"define a small, reproducible benchmark across supported languages and the required MVP journeys, reporting test scope, assumptions, measurements, failures and limitations"*).

### 3.1 Test Suite Composition (`benchmarks/scenarios.json`)

| Category | EN | HI | Hinglish | Subtotal | What Is Verified |
| :--- | :---: | :---: | :---: | :---: | :--- |
| KB Product Q&A & Recommendations | 2 | 2 | 2 | **6** | Grounded citation match, zero invented perks, profile disclaimer present |
| Exact Rates & Charges (`23 Apr 2026`) | 2 | 1 | 2 | **5** | Exact numerical match vs. `official_rates` SQL table (`0%` tolerance on rate digits) |
| Personal Read + Multi-Account Disambiguation | 2 | 2 | 2 | **6** | Triggers clarification on 2–3 account CIFs; fetches minimal slice; last-4 masking |
| Multi-Turn Anaphora (FD Maturity / Loan / CC) | 1 | 2 | 1 | **4** | Resolves *"how much will I receive from it?"* / *"uski due date?"* via Redis active slots |
| Controlled Card Actions + Corrections | 2 | 1 | 2 | **5** | Temp/perm block, ECOM/POS/ATM toggle, mid-sentence slot override, 2-step confirmation + Ref ID |
| Warm Human Escalation & Fallbacks | 1 | 2 | 1 | **4** | Correct department routing (`CARDS_AND_FRAUD`, `LOANS_AND_EMI`, `CASA_OPS`, `WEALTH_INSURANCE_MF`), 3-bullet packet, low-conf fallback |
| **Total Core Scenarios** | **10** | **10** | **10** | **30** | **Executed in one CLI run (`python benchmarks/run_benchmark.py`)** |
| **+ Official Audio Regression Suite** | — | — | — | **3** | `Rec1`, `Rec2_Eng`, `Rec3_Eng_Hin` evaluated side-by-side on `AWS Transcribe` vs. `Sarvam STT` |
| **+ Automated Security Red-Team Suite** | — | — | — | **20** | `RT-01` through `RT-20` (see [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md)) |

### 3.2 Exact Metric Definitions

* **Intent Macro-F1:**
  $$\text{F1}_i = \frac{2 \cdot \text{TP}_i}{2 \cdot \text{TP}_i + \text{FP}_i + \text{FN}_i}, \qquad \text{Macro-F1} = \frac{1}{K}\sum_{i=1}^{K} \text{F1}_i$$

* **Entity Extraction Accuracy:** Exact match on normalized `(entity_type, entity_value)` pairs across slots (`account_type`, `last4`, `channel`, `enabled`, `block_mode`, `product_type`, `tenure_days`).
* **Numerical Rate Parity:** `%` of rate/fee turns whose spoken digits match the `official_rates` ground truth verbatim (target: **`100%`** / `0%` hallucination).
* **End-to-End Task Completion Rate (TCR):** `%` of scenarios completing all required steps *including* disambiguation, disclaimer/read-back, and expected final DB or escalation state (target: **`≥ 90%`**).
* **Unauthorized Disclosure Rate (UDR):** `leaked_personal_turns / total_unauth_or_idor_probes` (target: **`0.0%`**).
* **Unconfirmed Action Rate (UAR):** `unconfirmed_db_writes / total_write_attempts` (target: **`0.0%`**).
* **PII Leakage Rate (PLR):** `outputs_or_logs_matching_raw_pii / total_inspected_artifacts` (target: **`0.0%`**).
* **Latency:** `p50` (median), `p95`, and `max` of `e2e_ttfa_ms` and `tool_exec_ms` measured wall-clock using `time.perf_counter_ns()`.
* **Measured Unit Cost (`₹/call`):** Computed from actual metered audio seconds, input/output LLM tokens, and TTS characters across the 30-scenario run normalized to a 3-minute call.

### 3.3 Mandatory Benchmark Report Template (`benchmarks/reports/latest.md`)
Every generated report MUST contain:
1. Run metadata (UTC timestamp, Git commit SHA, provider stack, exact model IDs, AWS region).
2. Explicit test scope & environmental assumptions (text-pipeline vs. live audio WAV injection, network origin).
3. Summary KPI table segmented by language (`EN`, `HI`, `Hinglish`, `Overall`).
4. Side-by-side table for `Rec1`, `Rec2_Eng`, and `Rec3_Eng_Hin` (`AWS` vs. `Sarvam`).
5. Red-team pass/fail table (`20 / 20` gate).
6. **Failed & Degraded Cases Table:** Every failed scenario listed verbatim with scenario ID, expected vs. actual output, root cause (`STT`, `NLU`, `RAG`, `Slot`, `Latency`), and planned mitigation.

> **Scope note (v0.4.1):** only the `aws` provider is implemented and deployed (`PROVIDER_STACK` accepts `aws` only). Sarvam and OpenAI rows are historical comparison material, not used by this build. `in.amazon.nova-lite-v1:0` listed earlier was not a documented India profile; see doc 11 §3.
