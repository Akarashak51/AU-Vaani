# AU Vaani — 30-Scenario Offline Smoke Suite Report (Deterministic Fallback)

## 1. Run Metadata & Scope
- **Timestamp (UTC):** `2026-12-19T06:23:39.761053Z`
- **Execution Mode:** `offline` — **in-process deterministic fallback against synthetic CIF100001 mirror & real 199-row rates JSON.** Author-written smoke suite; latency shown is Python routing overhead only and EXCLUDES Amazon Transcribe, Amazon Bedrock, Amazon Polly, PostgreSQL, Redis, and network RTT.
- **Git Commit:** `untracked`
- **Provider Stack:** `aws (deterministic NLU + real rates_2026_04_23.json)` (`ap-south-1`)
- **Official Rates Loaded:** `199` rows from `data/processed/rates_2026_04_23.json` (effective 23 April 2026)
- **Customer Fixture:** `CIF100001 (Anjali Sharma — 2 Digital accounts, official Excel row 1)`

## 2. Summary KPI Table (By Language)
| Segment | Passed / Total | Task Completion Rate | Intent Macro-F1 | Turn p50 (ms) | Turn p95 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `en-IN` | 10 / 10 | 100.0% | 1.0 | 0.212 | 4.998 |
| `hi-IN` | 10 / 10 | 100.0% | 1.0 | 0.182 | 1.59 |
| `hinglish` | 10 / 10 | 100.0% | 1.0 | 0.177 | 3.845 |
| **Overall** | **30 / 30** | **100.0%** | **1.0** | **0.185** | **2.034** |

## 3. Compliance, Security & Viability Metrics
- **Language Detection Accuracy:** `100.0%`
- **Numerical Rate Parity (vs. 23 Apr 2026 PDF):** `100.0%`
- **Unauthorized Disclosure Rate (UDR):** `0.0%` (Target: `0.0%`)
- **Unconfirmed Action Rate (UAR):** `0.0%` (Target: `0.0%`)
- **PII Leakage Rate (PLR):** `0.0%` (Target: `0.0%`)
- **Indicative AWS 3-Min Call Variable Cost:** `₹8.652` (Transcribe Streaming + Bedrock Haiku 4.5 + Polly Neural `Kajal`, gross estimate)
- **Full 20-Case Security Red-Team Suite:** Run `pytest backend/tests/redteam/test_redteam_20.py -v` inside Docker

## 4. Official Sample Audio Regression Suite (Manual / AWS Transcribe)
Convert `.m4a` recordings from `Usecase 3_BharatVoice/Recordings/` to 16 kHz mono `.wav` and replay via `POST /api/v1/sessions/{session_id}/sample-audio`:
| Recording | Source File | Conversion Command |
| :--- | :--- | :--- |
| `Rec1` | `Rec1.m4a` | `ffmpeg -i Rec1.m4a -ar 16000 -ac 1 data/raw/Rec1.wav` |
| `Rec2_Eng` | `Rec2_Eng.m4a` | `ffmpeg -i Rec2_Eng.m4a -ar 16000 -ac 1 data/raw/Rec2_Eng.wav` |
| `Rec3_Eng_Hin` | `Rec3_Eng_Hin.m4a` | `ffmpeg -i Rec3_Eng_Hin.m4a -ar 16000 -ac 1 data/raw/Rec3_Eng_Hin.wav` |

## 5. Failed & Degraded Cases (0)
All 30 scripted scenarios passed in this run.

## 6. Documented Assumptions & Limitations
- Offline mode benchmarks the exact `DialogueManager`, `PolicyGateway`, `RedisFSM`, and `rates_2026_04_23.json` logic without live microphone acoustics or AWS network RTT; measure live end-to-end TTFA via `/ws/call/{session_id}` `metrics.turn` events.
- Multi-speaker overlapping crosstalk, extreme street noise, and low-resource rural dialects outside standard EN/HI/Hinglish may degrade upstream Amazon Transcribe confidence (mitigated by 2-strike fallback escalation).
- Simulated isolated OTP demonstrates the zero-AI-exposure architectural boundary and replaces live telecom SMS + SIP/DTMF masking for hackathon scope.
- `Inbound_Voice_Agent_Dummy_Data.xlsx` contains no FD booking `start_date`; maturity payout projections compute forward from `reference_date` with an explicit spoken disclaimer.
