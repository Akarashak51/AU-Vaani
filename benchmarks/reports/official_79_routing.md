# AU Vaani — Official 79-Pair `Test Cases.docx` Routing Audit (Offline Deterministic Fallback)

- **Generated (UTC):** `2026-12-15T02:12:57.847118Z`
- **Engine Tested:** `deterministic_fallback (offline routing check — excludes live Bedrock, STT, TTS & manual answer grading)`
- **EN / HI Exact Route Agreement:** `77 / 79`

| Language | Routed to Tool | Honest Unavailable / Safe No-Op | Unmatched | Unsafe Card Stages (must be 0) |
| :--- | :---: | :---: | :---: | :---: |
| **English (79)** | 67 | 12 | 0 | **0** |
| **Hindi (79)** | 67 | 12 | 0 | **0** |

> **Honest Scope Note:** Checks deterministic intent/tool routing and unsafe-action suppression only. Not a substitute for live end-to-end human grading with Amazon Transcribe, Amazon Bedrock, Amazon Polly, PostgreSQL pgvector retrieval, and the 3 official .m4a recordings.

## Cases Where English & Hindi Routes Differ (or Are Unmatched)
| # | Section | EN Route | HI Route | English Prompt |
| :---: | :--- | :--- | :--- | :--- |
| 6 | 1. Savings Account | `get_savings_balance` | `get_official_rate` | Did I maintain the required balance this month, or will I be charged? |
| 36 | 4. Credit Card | `stage_debit_card_block` | `stage_credit_card_block` | My card is missing. Please block it immediately. |
