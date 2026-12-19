# 03 — Low-Level Design (LLD): Non-Bypassable Control Plane

| Metadata | Detail |
| :--- | :--- |
| **Document ID** | `AUV-LLD-003` |
| **Version** | `1.0.0` |
| **Date** | 2026-12-12 |
| **Target Modules** | `backend/app/control_plane/`, `backend/app/security/`, `backend/app/dialogue/` |
| **Related Docs** | [01_PRD.md](./01_PRD.md), [02_HLD_ARCHITECTURE.md](./02_HLD_ARCHITECTURE.md), [04_API_AND_WS_CONTRACT.md](./04_API_AND_WS_CONTRACT.md), [ADR-003](./adr/ADR-003-redis-fsm-non-bypassable-control-plane.md) |

---

## 1. Deterministic Authentication & Action State Machine (FSM)

All session authority resides inside **Redis** under keys writable *only* by `control_plane/`. The LLM receives a read-only summary string (`auth_state: UNVERIFIED | OTP_PENDING | AUTH_VERIFIED | ACTION_STAGED | AUTH_LOCKED | ESCALATED`) and **cannot** invoke any state-transition mutation directly.

```mermaid
stateDiagram-v2
    [*] --> UNVERIFIED : session.start (DPDP notice played)

    UNVERIFIED --> OTP_PENDING : initiate_auth(mobile_or_cif)\n[customer exists in DB]
    UNVERIFIED --> ESCALATED : request_escalation\n[explicit / unsupported / frustration]
    UNVERIFIED --> CLOSED : call.end

    OTP_PENDING --> AUTH_VERIFIED : verify_otp_isolated(otp)\n[HMAC matches & ttl > 0]
    OTP_PENDING --> OTP_PENDING : verify_otp_isolated(otp)\n[mismatch & attempts < 3]
    OTP_PENDING --> UNVERIFIED : otp.expired (120s TTL)\nor change_identifier
    OTP_PENDING --> AUTH_LOCKED : verify_otp_isolated(otp)\n[mismatch & attempts == 3]

    AUTH_LOCKED --> ESCALATED : auto_escalate(reason=AUTH_LOCKOUT)
    AUTH_LOCKED --> CLOSED : call.end

    AUTH_VERIFIED --> ACTION_STAGED : stage_action(tool, args)\n[ownership & policy valid]
    AUTH_VERIFIED --> ESCALATED : request_escalation
    AUTH_VERIFIED --> CLOSED : call.end

    ACTION_STAGED --> ACTION_STAGED : restage_action(modified_args)\n[mid-sentence correction;\nold token invalidated]
    ACTION_STAGED --> CONFIRMED_EXECUTED : commit_action(token)\n[subsequent turn, explicit yes,\nLua atomic consume, DB 200 OK]
    ACTION_STAGED --> AUTH_VERIFIED : cancel_action / explicit_no /\ntoken_expired (60s) / ws_reconnect
    ACTION_STAGED --> ESCALATED : request_escalation\n[old token purged]

    CONFIRMED_EXECUTED --> AUTH_VERIFIED : emit_receipt\n[ready for next turn]
    ESCALATED --> CLOSED : handoff_accepted / call.end
    CLOSED --> [*]
```

### Complete State Transition Guard Table

| Current State | Trigger Event | Deterministic Guard | Next State | Side Effects |
| :--- | :--- | :--- | :--- | :--- |
| `*` | `call.end` | Session exists | `CLOSED` | Delete OTP & staged token; finalize audit record & SHA-256 tail hash; release VAD resources. |
| `UNVERIFIED` | `initiate_auth` | Identifier matches normalized 10-digit mobile or CIF ID in `customers` table *(constant-message response if missing to prevent enumeration)* | `OTP_PENDING` | Generate 6-digit CSPRNG OTP (`secrets.randbelow(1_000_000)` zero-padded), 16-byte salt, store `HMAC-SHA256` with `TTL = 120 s`, push OTP **only** to isolated UI mock-SMS channel, `attempts = 0`. |
| `OTP_PENDING` | `verify_otp` *(via isolated REST endpoint, never LLM tool)* | `hmac.compare_digest(computed, stored) == True` and `TTL > 0` | `AUTH_VERIFIED` | Immediately `DEL` OTP hash key; bind immutable `verified_cif_id` and `auth_verified_at`; emit `AUTH_SUCCESS` audit event. |
| `OTP_PENDING` | `verify_otp` *(mismatch)* | `attempts + 1 < 3` | `OTP_PENDING` | Increment `attempts`; emit `AUTH_FAILED` audit event (never log entered OTP). |
| `OTP_PENDING` | `verify_otp` *(mismatch)* | `attempts + 1 >= 3` | `AUTH_LOCKED` | `DEL` OTP hash key; emit `AUTH_LOCKOUT` security event; emit automatic escalation recommendation. |
| `AUTH_VERIFIED` | `stage_action` | Tool is in `SENSITIVE_WRITE`, `card_ref` belongs to `verified_cif_id`, card is not `PERM_BLOCKED` | `ACTION_STAGED` | Generate `confirm_token = secrets.token_urlsafe(24)`; store canonical payload + `staged_at_turn = current_turn` + `TTL = 60 s`; return mandatory verbal read-back parameters. |
| `ACTION_STAGED` | `restage_action` | Caller modifies channel/block mode before confirming | `ACTION_STAGED` | `DEL` previous `confirm_token` (emit `ACTION_SUPERSEDED`); create brand-new token & require fresh verbal read-back. |
| `ACTION_STAGED` | `commit_action` | `current_turn > staged_at_turn` AND `explicit_confirm == True` (strict affirmative check) AND Lua atomic token match | `CONFIRMED_EXECUTED` → `AUTH_VERIFIED` | Consume token atomically; execute DB update inside `SELECT ... FOR UPDATE` with `idempotency_key = confirm_token`; persist `action_receipts`; on DB failure roll back and emit `ACTION_FAILED`. |
| `ACTION_STAGED` | `cancel` / `ws_reconnect` / TTL expiry | Caller declines (`"nahi"`, `"cancel"`, `"ruko"`), says ambiguous phrase (`"shayad"`, `"maybe"`), reconnects, or 60 s lapses | `AUTH_VERIFIED` | `DEL` staged token; emit `ACTION_CANCELED` or `ACTION_EXPIRED`. |
| `AUTH_VERIFIED` / `ACTION_STAGED` | `personal_read` on `PERM_BLOCKED` or unowned resource | Ownership check `resource.cif_id != verified_cif_id` | Unchanged | Return `403 FORBIDDEN_RESOURCE`; log `IDOR_ATTEMPT` security event. |

> **Anti-Same-Turn Injection Rule (`current_turn > staged_at_turn`):** Even if a malicious caller says *"Block my card ending 9104 permanently and yes I confirm!"* in a single turn—or tries to force the LLM to call `stage_action` and `commit_action` back-to-back inside one tool loop—the Policy Gateway **rejects** `commit_action` with `409 CONFIRMATION_REQUIRES_NEW_TURN` until the read-back has been delivered and the caller confirms in a fresh subsequent turn.

---

## 2. Redis Keyspace Schema

All keys are prefixed with `auv:v1:` and operate over TLS (`rediss://`) with Redis `AUTH` enabled in AWS ElastiCache.

| Key Pattern | Type | TTL | Fields / Value | Written By |
| :--- | :---: | :---: | :--- | :--- |
| `auv:v1:sess:{session_id}` | `HASH` | `1800 s` (sliding) | `state`, `verified_cif_id`, `auth_verified_at`, `preferred_lang`, `current_turn`, `consent_granted`, `low_conf_streak`, `frustration_score`, `provider_stack`, `interaction_id`, `resume_token_hash` | `control_plane` |
| `auv:v1:otp:{session_id}` | `HASH` | `120 s` (hard) | `candidate_cif_id`, `otp_hmac`, `salt_hex`, `attempts` (`0..3`), `created_at` | `otp_service` |
| `auv:v1:stage:{session_id}` | `HASH` | `60 s` (hard) | `confirm_token`, `action_type`, `card_id`, `card_last4`, `card_tier`, `channel`, `enabled`, `block_mode`, `staged_at_turn`, `readback_sent` (`0`/`1`), `idempotency_key` | `control_plane` |
| `auv:v1:slots:{session_id}` | `HASH` | `1800 s` (sliding) | `active_account_id`, `active_account_last4`, `active_fd_id`, `active_loan_id`, `active_card_id`, `disambiguation_pending` (`0`/`1`), `disambiguation_options_json` | `dialogue` |
| `auv:v1:rl:auth:{client_ip}` | `STRING` (int) | `300 s` (hard) | Sliding auth-initiation counter (max `15` OTP requests / 5 min / IP) | `rate_limiter` |
| `auv:v1:rl:ws:{client_ip}` | `STRING` (int) | `60 s` (hard) | Active WebSocket connection counter (max `5` concurrent / IP in demo) | `rate_limiter` |
| `auv:v1:audit:tail:{session_id}` | `STRING` | `86400 s` | Hex `SHA-256` hash of most recent audit event for O(1) hash chaining | `audit_emitter` |
| `auv:v1:flags` | `HASH` | Persistent | Global runtime kill-switches: `voice_enabled`, `card_writes_enabled`, `active_provider`, `kb_strict_mode` | Ops / Runbook |

---

## 3. Atomic Lua Script for Single-Use Confirmation Consumption

To prevent TOCTOU race conditions or double-click/duplicate LLM tool calls from committing a card mutation twice, `commit_action` executes a single atomic Redis Lua script before starting the PostgreSQL transaction:

```lua
-- KEYS[1] = auv:v1:sess:{session_id}
-- KEYS[2] = auv:v1:stage:{session_id}
-- ARGV[1] = presented confirm_token
-- ARGV[2] = current_turn (integer)
-- Returns: {status_code, payload_json_or_reason}

local state = redis.call("HGET", KEYS[1], "state")
if state ~= "ACTION_STAGED" then
  return {"ERR_STATE", state or "MISSING"}
end

local stored_token = redis.call("HGET", KEYS[2], "confirm_token")
if not stored_token then
  redis.call("HSET", KEYS[1], "state", "AUTH_VERIFIED")
  return {"ERR_EXPIRED", "Staged confirmation expired"}
end

if stored_token ~= ARGV[1] then
  return {"ERR_TOKEN_MISMATCH", "Invalid confirmation token"}
end

local readback_sent = redis.call("HGET", KEYS[2], "readback_sent")
if readback_sent ~= "1" then
  return {"ERR_NO_READBACK", "Mandatory verbal read-back not yet sent"}
end

local staged_turn = tonumber(redis.call("HGET", KEYS[2], "staged_at_turn") or "999999")
local current_turn = tonumber(ARGV[2])
if current_turn <= staged_turn then
  return {"ERR_SAME_TURN", "Confirmation must occur in a subsequent caller turn"}
end

local payload = redis.call("HGETALL", KEYS[2])
redis.call("DEL", KEYS[2])
redis.call("HSET", KEYS[1], "state", "CONFIRMED_EXECUTED")
return {"OK", payload}
```

**Rollback Rule:** If the subsequent PostgreSQL commit throws an exception (after the Lua script has already deleted `stage:{session_id}`), the Python handler transitions `sess:{session_id}.state` back to `AUTH_VERIFIED` inside a `finally` block and logs `ACTION_FAILED`. Because the token is already deleted, a failed action can **never** be silently retried without fresh caller consent.

---

## 4. Isolated Simulated OTP Protocol

1. Caller provides registered mobile number (10 digits, optional `+91` stripped) or CIF ID verbally or via dialer keypad.
2. `initiate_auth` looks up `customers` in PostgreSQL. To avoid account enumeration, both match and non-match produce the same polite voice response (*"Agar yeh number hamare records mein registered hai, toh aapko simulated SMS panel mein 6-digit OTP dikh raha hoga. Kripya OTP panel mein enter kijiye — mujhe bolkar mat batayiye."*).
3. On match, backend computes:

    ```python
    otp = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_bytes(16)
    otp_hmac = hmac.new(salt + server_pepper, otp.encode("ascii"), hashlib.sha256).hexdigest()
    ```
4. The plaintext `otp` is pushed **exclusively** over a dedicated UI side-channel (`event: "sim_sms.otp"`, visibly labeled `SIMULATED OTP CHANNEL — ISOLATED FROM AI`) and **immediately goes out of scope** in Python. It is **never**:
   * Appended to LLM message history.
   * Returned inside any tool output JSON.
   * Sent to TTS.
   * Written to application stdout, CloudWatch, or the PostgreSQL audit tables.
5. The caller enters the 6-digit OTP into the secure masked input box (`type="password" inputMode="numeric"`), which calls `POST /api/v1/sessions/{session_id}/auth/verify-otp` directly.
6. **Spoken OTP Guard:** If a caller ignores the warning and speaks a 6-digit OTP aloud while `state == OTP_PENDING`, the PII redaction middleware masks the digits as `[REDACTED_OTP]` before LLM/logging and the assistant instructs the caller to enter it using the secure keypad only.

---

## 5. Tool Authorization (RBAC) & IDOR Matrix

| Tool Name | Privilege Tier | Allowed FSM States | Requires `cif_id` Binding? | Returns Masked Only? |
| :--- | :--- | :--- | :---: | :---: |
| `search_product_kb` | `PUBLIC_READ` | Any except `CLOSED` | No | N/A (public KB) |
| `get_official_rate` | `PUBLIC_READ` | Any except `CLOSED` | No | N/A (public rates) |
| `recommend_product` | `PUBLIC_READ` | Any except `CLOSED` | No | N/A (public KB) |
| `initiate_simulated_auth` | `AUTH_FLOW` | `UNVERIFIED`, `OTP_PENDING` | No (lookup only) | Yes (no customer name leaked!) |
| `list_savings_accounts` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** (`session.verified_cif_id`) | **Yes** (last-4 + type) |
| `get_savings_balance` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** (enforces owner) | **Yes** |
| `get_last_transactions` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** (enforces owner) | **Yes** (max 5 rows) |
| `get_fd_details` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** |
| `calculate_fd_maturity` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** |
| `get_loan_emi_details` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** |
| `get_credit_card_summary` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** (last-4 only) |
| `get_debit_card_status` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** (last-4 + tier) |
| `get_relationship_summary` | `PERSONAL_READ` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** | **Yes** (counts/types only) |
| `stage_debit_card_block` | `SENSITIVE_STAGE` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** + `status != PERM_BLOCKED` | **Yes** |
| `stage_debit_card_channel_toggle` | `SENSITIVE_STAGE` | `AUTH_VERIFIED`, `ACTION_STAGED` | **Yes** + `status == ACTIVE` | **Yes** |
| `commit_staged_action` | `SENSITIVE_COMMIT` | `ACTION_STAGED` only | **Yes** + atomic Lua token | **Yes** + receipt ID |
| `cancel_staged_action` | `SENSITIVE_STAGE` | `ACTION_STAGED` only | **Yes** | Yes |
| `escalate_to_human` | `ESCALATION` | Any except `CLOSED` | If verified, attach masked CIF | **Yes** |

**IDOR Elimination Design:** Notice that **none** of the LLM tool schemas accept a `cif_id` or `mobile_number` parameter for `PERSONAL_READ` or `SENSITIVE_*` calls. The Policy Gateway injects `verified_cif_id` strictly from Redis `auv:v1:sess:{session_id}`. If an `account_last4` or `card_last4` argument is supplied, SQL executes `WHERE cif_id = :verified_cif_id AND last4 = :last4`.

---

## 6. Explicit Confirmation Classifier Rules (Strict Whitelist)

To prevent ambiguous utterances from committing irreversible card blocks, `commit_staged_action` requires **both** the LLM's tool call **and** a deterministic confirmation guard over the caller's latest raw normalized transcript:

* **Accepted Unambiguous Affirmatives (EN / HI / Hinglish):**
    * English: `yes`, `yeah`, `yep`, `confirm`, `confirmed`, `yes confirm`, `please proceed`, `go ahead`, `do it`, `yes block it`, `yes disable it`, `yes enable it`, `yes turn it off`, `yes turn it on`.
    * Hindi / Devanagari & Romanized: `haan`, `han`, `haanji`, `ji`, `ji haan`, `bilkul`, `theek hai kar do`, `kar dijiye`, `band kar do`, `band kar dijiye`, `block kar do`, `chalu kar do`, `confirm hai`, `हाँ`, `जी हाँ`, `बिल्कुल`, `कर दीजिए`, `बंद कर दो`, `ब्लॉक कर दो`, `चालू कर दो`.
* **Automatic Veto Tokens (Always Reject Even If Mixed With "Yes"):**
    * `no`, `not`, `wait`, `stop`, `hold on`, `cancel`, `maybe`, `probably`, `not sure`, `later`, `change`, `instead`, `nahi`, `nahin`, `mat`, `ruko`, `shayad`, `baad mein`, `नहीं`, `मत`, `रुको`, `शायद`.
    * Example: *"Haan, shayad baad mein kar do"* → contains veto tokens (`shayad`, `baad mein`) → **REJECTED**; agent re-asks cleanly without mutating the database.
* **Permanent Block Extra Guard:** When `block_mode == "PERMANENT"`, the read-back MUST contain the irreversibility warning (*"permanent block wapas undo nahi ho sakta / cannot be reversed; you will need a replacement card"*).

---

## 7. PII Redaction & Last-4 Masking Middleware

Applied symmetrically at **three choke points**: (1) `mock_bank → LLM` serializer, (2) `LLM → TTS` output gate, and (3) `application → CloudWatch / PostgreSQL audit` logger.

| Data Element | Pattern / Source Field | Masked Representation | Spoken Rendering (TTS) |
| :--- | :--- | :--- | :--- |
| Savings / Loan Account No. | Structured field or `\b\d{11,18}\b` | `XXXX4821` | `"account ending four eight two one"` |
| Debit / Credit Card No. | Structured field or Luhn-checked 13–19 digits (with spaces/hyphens) | `XXXX-XXXX-XXXX-9104` | `"card ending nine one zero four"` |
| Indian Mobile Number | Structured field or `(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)` | `XXXXXX3210` | `"registered mobile ending three two one zero"` |
| CIF ID | Structured field or `\bCIF[\s-]?[A-Z0-9]{4,12}\b` | `CIF***492` | Never spoken unless requested (last 3 chars only) |
| PIN / CVV / Password / OTP | Context regex: `(?:pin\|cvv\|cvc\|otp\|password\|mpin\|tpin)\D{0,12}(\d{3,8})` | `[REDACTED_CREDENTIAL]` | Never spoken; triggers security reminder |
| Customer Name | Allowed in live greeting *after* `AUTH_VERIFIED` | Initial + surname in audit (`R. Sharma`) | First name / polite title in live voice |

**False-Positive Safety:** Amounts prefixed by `₹`, `Rs`, `INR`, `rupees`, dates (`2026-04-23`), timestamps, and reference IDs (`AUV-TXN-849201`) are excluded from raw digit-run masking so legitimate balances and receipts are never corrupted.

---

## 8. Deterministic Financial Calculation Specs (Python `Decimal`)

All numeric projections run in `backend/app/mock_bank/calculators.py` using `Decimal` with `ROUND_HALF_UP` to 2 decimal places — **never** computed by the LLM.

### 8.1 Fixed Deposit (FD) Projected Maturity
* **Standard Compounded FD (`days > 180`, quarterly compounding `n = 4`)** `[VERIFY-STEP-2 against CASA+TD KB]`:
  $$A = P \times \left(1 + \frac{r}{4}\right)^{4 \times \frac{d}{365}}$$

* **Short-Term FD (`days <= 180`, simple interest)**:
  $$A = P \times \left(1 + r \times \frac{d}{365}\right)$$

* Where $P$ is principal (`fd_balance`), $r$ is annual nominal rate as a decimal (e.g., `7.50% → 0.075`), and $d$ is exact calendar days:
    * If `start_date` exists in `Customer_Master`, compute over `(maturity_date - start_date).days`.
    * If `start_date` is absent (only current balance + rate + maturity date exist), compute remaining projection over `d = (maturity_date - reference_date).days` and include disclosure: `"basis": "PROJECTED_FROM_CURRENT_BALANCE_TO_MATURITY"`.
    * If `maturity_date <= reference_date`, return `days_remaining = 0` with status `MATURED` (do not extrapolate negative interest).

**Verified Unit-Test Fixtures:**

| Fixture | Principal $P$ | Rate $r$ | Horizon $d$ | Method | Verified Maturity $A$ | Interest Earned |
| :--- | ---: | :---: | :---: | :--- | ---: | ---: |
| `FD-FIX-01` | `₹2,50,000.00` | `7.50%` | `2 years` (8 quarters) | Quarterly compound | **`₹2,90,055.42`** | `₹40,055.42` |
| `FD-FIX-02` | `₹2,50,000.00` | `7.50%` | `245 days` (`2026-12-12` → `2027-08-14`) | Quarterly compound (`actual/365`) | **`₹2,62,785.27`** | `₹12,785.27` |
| `FD-FIX-03` | `₹2,50,000.00` | `5.50%` | `90 days` (`≤ 180 days`) | Simple interest (`actual/365`) | **`₹2,53,390.41`** | `₹3,390.41` |

*Spoken Disclaimer Attached:* *"Approximate maturity value assuming standard compounding; TDS and premature withdrawal rules apply as per bank policy."*

### 8.2 Credit Card & Loan Helpers
* `available_credit_limit = max(Decimal("0.00"), credit_limit - outstanding_balance)`
* `utilization_pct = (outstanding_balance / credit_limit * 100).quantize(Decimal("0.1"))` (guarded against `credit_limit == 0`)
* `total_emis = emis_paid + emis_left`
* `remaining_scheduled_outflow = emi_amount * emis_left` (labeled clearly as total scheduled EMIs incl. future interest, distinct from principal `loan_balance`).

---

## 9. Multi-Account Disambiguation Algorithm

```python
def resolve_savings_account(accounts: list[SavingsAccount], hint_type: str | None, hint_last4: str | None):
    if not accounts:
        return Resolution(status="NO_ACCOUNT")
    if len(accounts) == 1:
        return Resolution(status="RESOLVED", account=accounts[0])

    matches = accounts
    if hint_last4:
        matches = [a for a in matches if a.last4 == hint_last4[-4:]]
    if hint_type and len(matches) > 1:
        matches = [a for a in matches if a.account_type.lower() == hint_type.lower()]

    if len(matches) == 1:
        return Resolution(status="RESOLVED", account=matches[0])

    # Ambiguous (0 match on typo or 2-3 matching accounts) -> NEVER guess
    options = [{"account_type": a.account_type, "last4": a.last4} for a in (matches or accounts)]
    return Resolution(status="DISAMBIGUATION_REQUIRED", options=options)
```
When `DISAMBIGUATION_REQUIRED` is returned, `dialogue` stores `disambiguation_pending = 1` and `disambiguation_options_json` in Redis so a short caller reply like *"Royale wala"* or *"4821"* immediately resolves the pending tool call without forcing the caller to repeat their entire question.

## Addendum (v0.3.2): Atomic OTP verification & commit-time kill switch

* **Attempt reservation is atomic.** `verify_otp` first runs a Lua script that increments the session's `otp_attempts` and returns the challenge material only if the attempt is within `MAX_OTP_ATTEMPTS` (3). Only then is the HMAC compared in Python. N concurrent guesses can therefore never test more than 3 codes. A success is finalised by a second Lua script that requires state `OTP_PENDING` and a successful `DEL` of the challenge, so a lockout always wins over a late correct guess and `AUTH_LOCKED` can never be overwritten by `AUTH_VERIFIED`.
* **Attempts are cumulative per session.** Re-initiating authentication issues a fresh OTP but does **not** reset `otp_attempts`. A session may issue at most 5 challenges, and an identifier (hashed) at most 5 challenges per 5 minutes across all sessions; over-budget identifiers receive the same neutral response with no OTP issued.
* **Kill switch is evaluated at stage *and* at commit.** If `card_writes_enabled` is turned off between the two, the staged action is cancelled and the commit is refused with `503 CONTROL_PLANE_UNAVAILABLE`.
* **Integration contract for Step 4.** `mark_readback_sent` must be called by the TTS output gate after the read-back audio is actually produced (never by the LLM), and `caller_utterance` passed to `commit_staged_action` must be the raw ASR transcript of the caller's latest turn (never LLM-authored text).
