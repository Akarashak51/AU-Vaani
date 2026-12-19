# 07 — Regulatory Compliance, AI Governance & Trademark Policy

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-COMP-007` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Scope** | Prototype alignment with Indian banking AI, data protection & IP/trademark standards |
| **Related Docs** | [06_SECURITY_THREAT_MODEL.md](./06_SECURITY_THREAT_MODEL.md), [08_MODEL_CARD_VENDORS.md](./08_MODEL_CARD_VENDORS.md), [../NOTICE.md](../NOTICE.md) |

> **Legal Scope Disclaimer:** This document maps AU Vaani's engineering controls to applicable Indian regulatory frameworks for a hackathon proof-of-concept using **100% synthetic data**. Prior to any real-world bank deployment, formal sign-off by AU Small Finance Bank's Legal, Compliance, InfoSec, and Risk teams is mandatory.

---

## 1. RBI Responsible AI Governance Alignment

Aligned with the Reserve Bank of India's responsible-AI principles for Regulated Entities (FREE-AI framework / December 2026 Guidance on Responsible Adoption of AI in the Financial Sector):

| Governance Pillar | Control Implemented in AU Vaani | Evidence Location |
| :--- | :--- | :--- |
| **Transparency & Explainability** | Discloses AI identity at Turn 1; UI displays exact KB source citations, active FSM state, and tool execution trace; deterministic math explains FD payout inputs. | Turn-1 script + `frontend` Console + `docs/08_MODEL_CARD_VENDORS.md` |
| **Human-in-the-Loop / Oversight** | Hard scope boundary limits autonomous writes to reversible/user-confirmed debit card controls; disputes, KYC, fraud, low confidence, and frustration escalate live with full context. | `backend/app/escalation/` + Supervisor Console |
| **Fairness & Linguistic Inclusion** | Equal functional parity across English, Hindi, and Hinglish code-mixed speech; tested explicitly for accent & dialect degradation without penalizing rural phrasing. | `benchmarks/scenarios.json` + Model Card |
| **Safety, Guardrails & Red-Teaming** | Non-bypassable server-side control layer; deterministic rate tool eliminates rate hallucination; 20-case automated adversarial suite executed in CI. | `docs/03_LLD_CONTROL_PLANE.md` + `tests/redteam/` |
| **Third-Party AI & Vendor Risk** | Complete inventory of STT, LLM, TTS, and cloud providers documenting data residency, retention, training opt-out, fallback switching, and exit portability. | `docs/08_MODEL_CARD_VENDORS.md` + `ADR-001` |
| **Accountability, Audit & Monitoring** | Unique `interaction_id`, tamper-evident `SHA-256` hash chain, latency/error/cost dashboards, friction analytics surfacing recurring unresolved customer needs. | PostgreSQL `audit_events` / `interactions` / `escalations` + CloudWatch |
| **Emergency Kill-Switches** | Runtime Redis feature flags (`voice_enabled`, `card_writes_enabled`, `active_provider`, `kb_strict_mode`) halt autonomous writes instantaneously without redeploying code. | `PATCH /api/v1/admin/flags` + `docs/10_RUNBOOK_DEPLOYMENT.md` |

---

## 2. DPDP Act 2023 & DPDP Rules 2025 Control Checklist

| Statutory Provision | Requirement Summary | AU Vaani Implementation |
| :--- | :--- | :--- |
| **Sec. 5 — Notice & Informed Consent** | Clear, plain-language notice in English or Eighth Schedule language (incl. Hindi) stating data processed & purpose before/at collection. | Multilingual opening voice + UI consent notice logged as `consent_granted` + `consent_ts` + `consent_lang` in `au_vaani_audit`. |
| **Sec. 6 — Specific, Free & Withdrawable Consent** | Caller can decline/withdraw consent without dark patterns; consent covers only banking query handling. | Declining voice processing immediately offers human-agent transfer option without collecting personal details. |
| **Purpose Limitation & Data Minimization** | Process and fetch only data strictly necessary for the caller's stated purpose. | Projection-limited SQL reads (e.g., asking balance never fetches loan, FD, or credit card rows); full account numbers hashed at ETL time. |
| **Rule 6 — Reasonable Security Safeguards** | Encryption, obfuscation/masking, strict access control, visibility via logs, backup/resilience, and unauthorized-access log retention (**≥ 1 year**). | TLS 1.3 in transit, KMS AES-256 at rest, 3-point last-4 masking, IAM least privilege, RDS automated backups / PITR, S3 archival lifecycle configured for **365+ days** retention (append-only). |
| **Accuracy & Correction** | Maintain accurate data when making decisions affecting the Data Principal. | Deterministic ETL parity verification + official April 2026 rate sheet table + verified DB commit receipts. |
| **Data Principal Rights (Access & Erasure)** | Mechanism to inspect interaction data or request erasure when no longer legally required. | `/api/v1/audits/{id}` redacted export + simulated `/api/v1/privacy/erasure-request` endpoint (purges conversational transcript text while retaining legally mandated redacted audit metadata). |
| **Personal Data Breach Readiness** | Prompt detection, containment, and notification to Data Protection Board & affected principals. | High-severity alarms on repeated `IDOR_ATTEMPT` / `AUTH_LOCKOUT` / PII-scanner hits + incident playbook in [10_RUNBOOK_DEPLOYMENT.md](./10_RUNBOOK_DEPLOYMENT.md). |

### 2.1 Ready-to-Use Multilingual Opening Disclosure & Consent Scripts (Turn 1)

* **Bilingual Default (Call Connect — ~6 seconds spoken):**
  > *"Namaste! Main AU Vaani hoon — ek AI voice assistant prototype, jo simulated bank data use karta hai. Quality aur audit ke liye yeh call log ki jayegi. Kripya apna PIN, password, ya CVV mat batayiye. Aap Hindi, English, ya Hinglish mein baat kar sakte hain — main aapki kya madad kar sakti hoon?"*

* **English Variant:**
  > *"Hello! You're connected to AU Vaani, an AI voice assistant prototype using simulated bank data. This interaction is logged for quality and audit purposes. Please never share your PIN, password, or CVV. How may I assist you today?"*

* **Hindi Variant:**
  > *"नमस्ते! मैं एयू वाणी हूँ — एक एआई वॉइस असिस्टेंट प्रोटोटाइप, जो सिम्युलेटेड बैंक डेटा पर काम करता है। गुणवत्ता और ऑडिट के लिए यह कॉल लॉग की जाएगी। कृपया अपना पिन, पासवर्ड या सीवीवी न बताएं। मैं आपकी क्या सहायता कर सकती हूँ?"*

---

## 3. Data Localization & AI Training Opt-Out Posture

* **Primary Residency:** All compute, relational data and audit trails (`RDS PostgreSQL`), ephemeral state (`ElastiCache`), backups, and archives (`S3`) are pinned to **AWS `ap-south-1` (Mumbai)**.
* **Onshore Inference Routing:** When running the AWS-native adapter, IAM restricts `transcribe`, `polly`, and `bedrock` strictly to `aws:RequestedRegion IN ["ap-south-1", "ap-south-2"]` (India cross-region inference profile only).
* **Zero Training Usage:** Amazon Bedrock provides zero data retention for model training by default; AWS Organizations AI services opt-out policy is applied/documented for Transcribe and Polly. Any external provider enabled for hackathon benchmarking (`Sarvam` or Finale `OpenAI`) processes **exclusively synthetic hackathon records** and is documented in [08_MODEL_CARD_VENDORS.md](./08_MODEL_CARD_VENDORS.md).

---

## 4. Card Control & Payment Security Alignment

* Supports granular channel-wise debit card controls (`ECOM`, `POS`, `ATM` independent toggles) and temporary/permanent card blocking with explicit customer confirmation and unique reference receipts.
* Zero capture, voice playback, or persistence of sensitive authentication data (PIN, TPIN, MPIN, CVV/CVC, passwords, plaintext OTPs).
* Permanent block is strictly one-way (`PERM_BLOCKED`); re-enablement requires human escalation and card reissuance workflow.

---

## 5. Trademark, Brand & Synthetic Data Governance Rules

1. **No Official Impersonation:** UI, README, pitch deck, audio greeting, and emails MUST clearly describe AU Vaani as an independent **AUreka Hackathon Prototype by Akarashak's Team**, never as an official live AU Small Finance Bank helpline.
2. **Persistent Visual Tagging:** Top banner on every UI route displays: `AUreka Hackathon Prototype • Simulated Core Banking Integration • Synthetic Data Only`.
3. **Programmatic Tagging:** Every banking and session JSON response includes `"integration_mode": "SIMULATED_MOCK_BANK"`.
4. **Original Visual Styling & Assets:** Use original AU-inspired color tokens (`plum`, `amber`, `slate`) and original SVG icons/waveforms—do **not** scrape copyrighted photos, watermarked stock previews, or live public web pages for redistribution.
5. **Non-Imitative Voice:** Select only standard licensed synthetic voice presets (e.g., AWS Polly Neural `Kajal`, Sarvam Bulbul V4 Flash stock preset). Zero voice cloning or celebrity/executive impersonation.
6. **Attribution File:** Maintain root-level [../NOTICE.md](../NOTICE.md) acknowledging all third-party trademarks (AU Small Finance Bank, RuPay, Visa, Amazon Web Services, Sarvam AI, OpenAI) as property of their respective owners.
7. **Approved Input Exclusivity:** Do not mix unapproved external datasets or real personal customer records into the database or Git repository.
