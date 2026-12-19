# ADR-003: Server-Side Redis FSM + Atomic Lua Confirmation vs. Prompt-Enforced Guardrails

* **Status:** Accepted
* **Date:** 2026-12-12
* **Decision Makers:** Akarashak Mishra (`Akarashak's Team`)

## Context
Task 5 explicitly mandates: *"Enforce authentication, authorisation, confirmation and bank policy in a control layer the conversational AI cannot bypass, and safely handle attempts to obtain unauthorised information."* In voice banking, prompt injection, hallucinated tool calls, same-turn confirmation claims, and duplicate network retries pose critical security risks.

## Options Considered
1. **Option A — System-Prompt Instructions Only:** Telling the LLM *"always ask for OTP and confirmation before blocking a card."* Easily defeated by direct/Hinglish prompt injection, role-play, or long-context drift. Fails Task 5.
2. **Option B — In-Memory Python Dict Inside FastAPI:** Deterministic for a single process, but loses state on container restart, breaks under horizontal multi-worker/ECS scaling, and lacks native TTL expiry for OTPs (`120 s`) and staged tokens (`60 s`).
3. **Option C — Server-Side ElastiCache Valkey/Redis FSM + Atomic Lua Single-Use Token Script [CHOSEN]:** Externalizes session state, hashed OTPs, active slots, and single-use confirmation tokens into Redis with strict TTLs, `current_turn > staged_at_turn` enforcement, IDOR `cif_id` injection, strict affirmative/veto confirmation check, and fail-closed `503` semantics.

## Decision
Adopt **Option C** (`cache.t4g.micro` with TLS in `ap-south-1`, `$11.68/mo` or `~$5.84` for 15 days).

## Consequences
* **Positive:** Mathematically enforces Task 5 even if the LLM is 100% compromised by prompt injection; supports multi-worker horizontal scaling seamlessly; prevents double-execution race conditions via single-threaded Redis Lua atomicity; provides a live inspectable state stepper for the jury demo console.
* **Negative:** Introduces Redis as a hard runtime dependency for authenticated flows (mitigated by failing closed with `503` + safe escalation message, while public KB Q&A stays operational).
