# ADR-001: Modular Pluggable Voice Pipeline vs. Single-Vendor Speech-to-Speech

* **Status:** Accepted
* **Date:** 2026-12-12
* **Decision Makers:** Akarashak Mishra (`Akarashak's Team`)

## Context
AU Vaani must deliver low-latency (`≤ 1,200 ms` TTFA) English, Hindi, and Hinglish code-mixed voice conversations with barge-in, non-imitative speech, strict per-stage latency telemetry, India data-residency compatibility (`ap-south-1`), and cost predictability — while remaining ready to integrate AU Bank's optional ChatGPT API key if shortlisted for the Finale.

## Options Considered
1. **Option A — Locked End-to-End Speech-to-Speech API (single external vendor):** Fastest initial demo (~600–800 ms TTFA), but hides intermediate transcripts/confidences needed for deterministic PII redaction *before* LLM ingestion, lacks per-stage telemetry (STT vs. LLM vs. TTS ms), carries higher variable cost (`~$0.15 / ~₹12.60` per 3-min active call), and routes audio outside India.
2. **Option B — AWS-Native Cascaded Only (`Transcribe + Bedrock IN + Polly Neural Kajal`):** Strongest onshore compliance (`100%` Mumbai/Hyderabad), built-in Bedrock Guardrails, and ~`₹8–₹10/call` gross, but can lag purpose-built Indic models on heavy intra-sentence Hinglish code-switching.
3. **Option C — Modular Cascaded Pipeline with Pluggable Provider Adapters (`AWS` / `Sarvam` / `OpenAI`) [CHOSEN]:** Local `Silero VAD v5` + sentence-level streaming across async Python protocols (`STTProvider`, `LLMProvider`, `TTSProvider`), selectable via a single env/flag (`PROVIDER_STACK`).

## Decision
Adopt **Option C**. Both `aws` (strictly onshore `ap-south-1`) and `sarvam` (Indic code-mix, `~₹4.62` per 3-min call) ship behind identical interfaces, with an `openai` adapter stub ready for Finale key injection.

## Consequences
* **Positive:** Full control over pre-LLM PII scrubbing (spoken OTP/PIN/CVV never enters LLM context), exact deterministic confirmation whitelist over transcripts, fine-grained stage latency telemetry, zero vendor lock-in, automatic circuit-breaker failover, and objective side-by-side benchmarking on `Rec1`, `Rec2_Eng`, and `Rec3_Eng_Hin`.
* **Negative:** ~200–300 ms additional orchestration latency vs. native S2S (mitigated via 32 ms streaming PCM frames, incremental STT finalization, and clause-level streaming TTS to hold median TTFA at `~1,050–1,110 ms`) and slightly more adapter boilerplate.

> **Update (v0.4.1):** the build is strictly AWS. The adapter interface remains pluggable, but only the `aws` provider ships; `sarvam`/`openai` are not implemented. Amazon Transcribe needs the AWS Paid plan (doc 11 §2).
