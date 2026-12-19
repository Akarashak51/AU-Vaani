# 04 — API, WebSocket & Tool-Calling Contract

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-API-004` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Base URL (Local)** | `http://localhost:8000/api/v1` \| WS: `ws://localhost:8000/ws` |
| **Base URL (AWS `ap-south-1`)** | `https://<domain>/api/v1` \| WSS: `wss://<domain>/ws` |
| **Content Type** | `application/json; charset=utf-8` (REST) \| Binary PCM + JSON Text (WS) |
| **Related Docs** | [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [03_LLD_CONTROL_PLANE.md](./03_LLD_CONTROL_PLANE.md), [05_DATA_DICTIONARY.md](./05_DATA_DICTIONARY.md) |

---

## 1. Global Response Envelope & Conventions

* Every REST response returns HTTP header `X-Request-Id` and `X-Integration-Mode: SIMULATED_MOCK_BANK` (on banking/session endpoints).
* All JSON timestamps are **UTC ISO 8601** (`YYYY-MM-DDTHH:MM:SS.mmmZ`).
* All monetary amounts are serialized as **stringified decimal rupees** (e.g., `"250000.00"`) or `{ "amount_inr": "250000.00", "currency": "INR" }` to avoid IEEE-754 floating-point drift.
* Standardized error payload for `4xx` / `5xx`:

```json
{
  "error": {
    "code": "AUTH_REQUIRED",
    "message": "Customer authentication is required before accessing account details.",
    "interaction_id": "AUV-20261212-00142",
    "retryable": false,
    "details": {
      "current_state": "UNVERIFIED",
      "required_state": "AUTH_VERIFIED"
    }
  },
  "integration_mode": "SIMULATED_MOCK_BANK",
  "timestamp": "2026-12-12T08:15:22.410Z"
}
```

### Standard Error Code Catalog

| HTTP | Code | Meaning |
| :---: | :--- | :--- |
| `400` | `INVALID_PAYLOAD` | Malformed JSON, missing header, or unsupported audio codec |
| `401` | `INVALID_OTP` | OTP mismatch (includes `attempts_remaining`: `1` or `2`; never echoes OTP) |
| `403` | `AUTH_REQUIRED` | Personal read/write requested while state is not `AUTH_VERIFIED` |
| `403` | `FORBIDDEN_RESOURCE` | Ownership check failed (IDOR protection) |
| `404` | `RESOURCE_NOT_FOUND` | Session, audit record, or card reference not found |
| `409` | `CONFIRMATION_REQUIRES_NEW_TURN` | Attempted to commit staged action in the same turn it was staged |
| `409` | `CONFIRMATION_REQUIRED` | Missing/invalid/expired single-use `confirm_token` or veto word detected |
| `409` | `CARD_PERMANENTLY_BLOCKED` | Attempted unblock or channel toggle on a `PERM_BLOCKED` debit card |
| `422` | `VALIDATION_ERROR` | Schema constraint violation (e.g., unsupported channel enum) |
| `423` | `AUTH_LOCKED` | Session locked after 3 failed OTP attempts; human escalation offered |
| `429` | `RATE_LIMITED` | Client exceeded OTP or WebSocket concurrency threshold |
| `503` | `CONTROL_PLANE_UNAVAILABLE` | Fail-closed response when Redis is unreachable |

---

## 2. REST Endpoint Specification

| Method | Path | Purpose | Auth / Guard |
| :---: | :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Liveness probe (process up) | Public |
| `GET` | `/api/v1/ready` | Readiness probe (PostgreSQL + Redis + active provider flags) | Public |
| `POST` | `/api/v1/sessions` | Create inbound call session, record DPDP consent preference, return `session_id`, `interaction_id`, `ws_token` | Rate-limited |
| `GET` | `/api/v1/sessions/{session_id}` | Inspect sanitized session FSM state, active slots, language (for Console) | Session token |
| `POST` | `/api/v1/sessions/{session_id}/end` | End call gracefully, purge ephemeral Redis secrets, seal audit hash chain | Session token |
| `POST` | `/api/v1/sessions/{session_id}/auth/verify-otp` | **Isolated OTP verification channel** (bypasses LLM history completely) | Session token + `OTP_PENDING` |
| `POST` | `/api/v1/sessions/{session_id}/sample-audio` | Replay approved sample audio (`Rec1`, `Rec2_Eng`, `Rec3_Eng_Hin`) into active session | Session token |
| `GET` | `/api/v1/supervisor/escalations` | List open/resolved warm-handoff packets filtered by `department` | Demo Supervisor header |
| `POST` | `/api/v1/supervisor/escalations/{interaction_id}/ack` | Mark warm handoff accepted by specialist desk | Demo Supervisor header |
| `GET` | `/api/v1/audits` | Paginated audit explorer (filter: `language`, `outcome`, `escalated`, `date_from`, `date_to`) | Demo Supervisor header |
| `GET` | `/api/v1/audits/{interaction_id}` | Full PII-redacted event timeline for one interaction | Demo Supervisor header |
| `GET` | `/api/v1/audits/{interaction_id}/verify` | Recompute sequential `SHA-256` hash chain and return integrity status | Demo Supervisor header |
| `GET` | `/api/v1/audits/export` | Download redacted audit report (`format=json\|csv`) | Demo Supervisor header |
| `GET` | `/api/v1/analytics/summary` | Containment rate, escalations by dept/reason, unresolved topics, TTFA p50/p95, ₹/call cost | Demo Supervisor header |
| `GET` | `/api/v1/kb/rates` | Read-only deterministic lookup preview against *Rates at a Glance (23 Apr 2026)* | Public |
| `POST` | `/api/v1/privacy/erasure-request` | Simulated DPDP Data Principal erasure request for non-statutory session transcripts (retains statutory redacted audit metadata) | Demo Admin header |
| `PATCH` | `/api/v1/admin/flags` | Toggle runtime kill-switches (`voice_enabled`, `card_writes_enabled`, `active_provider`, `kb_strict_mode`) | Demo Admin header |

### 2.1 Sample REST Payloads

#### `POST /api/v1/sessions` — Request & Response
```json
{
  "preferred_language": "auto",
  "provider_stack": "aws",
  "consent_acknowledged": true,
  "channel": "WEB_SOFTPHONE"
}
```
```json
{
  "session_id": "sess_01JF0A7M9P2R6V8W4X1Y3Z5K7N",
  "interaction_id": "AUV-20261212-00142",
  "state": "UNVERIFIED",
  "provider_stack": "aws",
  "ws_url": "/ws/call/sess_01JF0A7M9P2R6V8W4X1Y3Z5K7N",
  "ws_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.example",
  "integration_mode": "SIMULATED_MOCK_BANK",
  "disclosure_notice": "You are connected to AU Vaani, an AI prototype using simulated bank data for AUreka Hackathon. Please do not share real PINs, passwords, or CVVs.",
  "created_at": "2026-12-12T08:15:00.000Z"
}
```

#### `POST /api/v1/sessions/{session_id}/auth/verify-otp` — Request & Response
```json
{
  "otp": "482913"
}
```
```json
{
  "verified": true,
  "state": "AUTH_VERIFIED",
  "cif_masked": "CIF***492",
  "customer_display_name": "Rohan",
  "integration_mode": "SIMULATED_MOCK_BANK",
  "verified_at": "2026-12-12T08:15:44.120Z"
}
```

#### `GET /api/v1/audits/{interaction_id}/verify` — Response
```json
{
  "interaction_id": "AUV-20261212-00142",
  "events_checked": 11,
  "chain_valid": true,
  "genesis_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "tail_hash": "9f3b8c2a1d4e7f605128a9b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f7",
  "pii_redaction_verified": true,
  "verified_at": "2026-12-12T08:18:02.005Z"
}
```

---

## 3. Caller Voice WebSocket Contract (`/ws/call/{session_id}`)

Authenticate via short-lived query/subprotocol token (`Sec-WebSocket-Protocol: auv.v1, <ws_token>`).

### 3.1 Binary Audio Framing (Both Directions)
* **Sample Rate:** `16,000 Hz`
* **Encoding:** Linear PCM, 16-bit signed little-endian (`int16`)
* **Channels:** `1` (mono)
* **Client → Server Frame Size:** `512 samples` = **`32.0 ms`** = **`1,024 bytes`** *(exact native window for Silero VAD v5 at 16 kHz; bitrate = `256 kbps`; `~5.49 MiB` per 3-minute unidirectional stream)*
* **Server → Client TTS Frame Size:** Streamed `16 kHz int16 PCM` chunks (`2,048`–`4,096` bytes) prefixed by a JSON `tts.start` frame carrying `generation_id` so the client instantly drops stale audio after a `barge_in`.

### 3.2 Client → Server JSON Control Events
```json
{ "type": "ping", "ts": 1765527300120 }
```
```json
{ "type": "playback.offset", "turn_id": 4, "generation_id": 7, "played_ms": 1420 }
```
```json
{ "type": "language.override", "language": "hinglish" }
```
```json
{ "type": "text.fallback", "text": "Mera Value account ka balance batao" }
```
*(The `text.fallback` event powers silent environments, accessibility, and deterministic automated benchmarking through the exact same Dialogue + Policy Gateway stack.)*

### 3.3 Server → Client JSON Control Events

| `type` | Trigger | Key Payload Fields |
| :--- | :--- | :--- |
| `session.ready` | WS authenticated | `session_id`, `interaction_id`, `state`, `provider_stack` |
| `vad.status` | Speech start/end detected | `speaking` (bool), `probability` (0–1) |
| `transcript.partial` | Streaming interim STT | `turn_id`, `text`, `detected_language` |
| `transcript.final` | End-of-turn finalized STT (PII-masked) | `turn_id`, `text`, `detected_language`, `confidence` |
| `barge_in` | Caller interrupted assistant TTS | `canceled_turn_id`, `new_generation_id`, `vad_trigger_ms` |
| `fsm.transition` | Server-side Redis FSM moved | `from_state`, `to_state`, `reason`, `ts` |
| `sim_sms.otp` | **Isolated mock-SMS UI drawer only** | `otp`, `expires_in_sec: 120`, `masked_mobile`, `warning` |
| `tool.executed` | Policy Gateway returned outcome | `turn_id`, `tool_name`, `status`, `masked_summary`, `latency_ms`, `integration_mode` |
| `assistant.text` | Finalized assistant spoken reply + citations | `turn_id`, `text`, `language`, `citations[]`, `disclaimer_applied` |
| `tts.start` / `tts.end` | Marks boundaries of binary PCM audio frames | `turn_id`, `generation_id`, `sample_rate: 16000` |
| `handoff.triggered` | Warm transfer initiated | `department`, `interaction_id`, `summary_bullets[]`, `auth_status` |
| `metrics.turn` | End-of-turn telemetry snapshot | `turn_id`, `vad_end_ms`, `stt_final_ms`, `llm_ttft_ms`, `tool_exec_ms`, `tts_ttfb_ms`, `e2e_ttfa_ms`, `est_cost_inr` |
| `error` | Recoverable or fatal stream error | `code`, `message`, `retryable` |

---

## 4. Supervisor Live WebSocket Contract (`/ws/supervisor`)

Pushes real-time department handoffs and active-call health snapshots to the Right-Pane Operations Console:

```json
{
  "type": "escalation.new",
  "payload": {
    "interaction_id": "AUV-20261212-00142",
    "department": "CARDS_AND_FRAUD",
    "priority": "HIGH",
    "trigger_reason": "UNAUTHORIZED_TRANSACTION_DISPUTE",
    "auth_status": "AUTH_VERIFIED",
    "cif_masked": "CIF***492",
    "customer_masked_name": "R. Sharma",
    "preferred_language": "hinglish",
    "sentiment": "FRUSTRATED",
    "summary_bullets": [
      "Caller reported an unrecognized INR 14,500.00 e-commerce transaction on Visa Gold debit card ending 9104.",
      "ECOM channel was disabled after explicit confirmation (Ref: AUV-TXN-849201).",
      "Requires human specialist for formal fraud dispute filing and chargeback."
    ],
    "actions_completed": [
      {
        "action": "DISABLE_DEBIT_CARD_ECOM",
        "card_last4": "9104",
        "receipt_id": "AUV-TXN-849201",
        "status": "VERIFIED"
      }
    ],
    "recommended_next_step": "Skip identity re-verification; open dispute workflow for card ending 9104.",
    "integration_mode": "SIMULATED_MOCK_BANK",
    "escalated_at": "2026-12-12T08:17:19.882Z"
  }
}
```

---

## 5. LLM Function-Calling Tool Schemas (Strict Subset)

All tool declarations enforce `"additionalProperties": false` and **omit `cif_id` / `mobile_number`** on personal endpoints so the model cannot request another customer's identity.

```json
[
  {
    "name": "get_official_rate",
    "description": "Deterministic lookup from AU Bank Rates at a Glance (effective 23 April 2026). Always use for interest rates, slabs, or fees.",
    "parameters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "product_type": {
          "type": "string",
          "enum": ["SAVINGS", "FIXED_DEPOSIT", "RECURRING_DEPOSIT", "HOME_LOAN", "PERSONAL_LOAN", "VEHICLE_LOAN", "CREDIT_CARD", "DEBIT_CARD_FEE"]
        },
        "customer_segment": {
          "type": "string",
          "enum": ["GENERAL", "SENIOR_CITIZEN"],
          "default": "GENERAL"
        },
        "tenure_days": { "type": "integer", "minimum": 1, "maximum": 3650 },
        "amount_inr": { "type": "number", "minimum": 0 }
      },
      "required": ["product_type"]
    }
  },
  {
    "name": "get_savings_balance",
    "description": "Fetch masked balance for a single savings account of the authenticated caller. Omit hints if caller did not specify account; gateway triggers disambiguation when >1 account exists.",
    "parameters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "account_type_hint": {
          "type": "string",
          "enum": ["BSBDA", "Vikaas", "Digital", "Value", "Platinum", "Royale"]
        },
        "account_last4_hint": {
          "type": "string",
          "pattern": "^[0-9]{4}$"
        }
      }
    }
  },
  {
    "name": "stage_debit_card_block",
    "description": "Step 1 of 2: Stage a temporary or permanent debit card block. Does NOT execute immediately; returns read-back fields for explicit caller confirmation.",
    "parameters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "card_last4_hint": { "type": "string", "pattern": "^[0-9]{4}$" },
        "block_mode": { "type": "string", "enum": ["TEMPORARY", "PERMANENT"] },
        "reason": { "type": "string", "minLength": 3, "maxLength": 160 }
      },
      "required": ["block_mode", "reason"]
    }
  },
  {
    "name": "stage_debit_card_channel_toggle",
    "description": "Step 1 of 2: Stage enabling or disabling ECOM, POS, or ATM usage on an ACTIVE debit card. Does NOT execute until confirmed in a subsequent turn.",
    "parameters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "card_last4_hint": { "type": "string", "pattern": "^[0-9]{4}$" },
        "channel": { "type": "string", "enum": ["ECOM", "POS", "ATM"] },
        "enabled": { "type": "boolean" }
      },
      "required": ["channel", "enabled"]
    }
  },
  {
    "name": "commit_staged_action",
    "description": "Step 2 of 2: Execute a previously staged card action ONLY after reading back details and receiving explicit affirmative confirmation in a subsequent caller turn.",
    "parameters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "confirm_token": { "type": "string", "minLength": 16 }
      },
      "required": ["confirm_token"]
    }
  }
]
```

## Addendum (v0.3.2): Session token & throttling

* `POST /api/v1/sessions` returns `ws_token`. **Every** session-scoped REST call (`GET /sessions/{id}`, `POST /sessions/{id}/end`, `POST /sessions/{id}/auth/verify-otp`) must send it as `X-Session-Token: <ws_token>` or `Authorization: Bearer <ws_token>`. A missing session and a wrong token both return `403 AUTH_REQUIRED` (no session-id probing).
* Throttles (per client IP): session creation 5/min and OTP verification 20/5 min when `APP_ENV` is `staging`/`production`; 120/min and 200/5 min when `APP_ENV=local` so demos and the 30-case benchmark are not blocked. Exceeding returns `429 RATE_LIMITED`.
* `escalate_to_human.department` must be one of `CARDS_AND_FRAUD`, `LOANS_AND_EMI`, `CASA_OPS`, `WEALTH_INSURANCE_MF` (else `400 INVALID_PAYLOAD`). `get_last_transactions.limit` must be an integer; it is clamped to 1–5.
