# Changelog

## v1.1.2
- **Fix (HTTP 500 on sample audio):** the live-call WebSocket kept its DB transaction open for the whole call and held the new `interactions` row, so any HTTP request touching the same call (`/sample-audio`) hung, then failed with `duplicate key ... interactions_pkey`. The row is now committed on connect and `ensure_interaction` is race-safe (`INSERT ... ON CONFLICT DO NOTHING`).
- **Fix:** a TTS (Polly) outage no longer leaves an unhandled task exception; the server sends `tts.error` and the UI falls back to browser speech.
- **Free voice mode (no AWS):** with "Offline Mock Audio" ticked the browser listens (Web Speech API, Edge/Chrome) and speaks replies (speechSynthesis). Clear on-screen status and error hints for mic problems.
- **Optional local Whisper STT:** `LOCAL_STT=whisper` gives real, different transcripts for the sample recordings without AWS (`pip install faster-whisper`).
- **Dev tooling:** `scripts/wsl_setup.sh`, `scripts/wsl_start.sh`, `scripts/wsl_doctor.sh` and `docs/13_RUN_LOCAL_WSL_NO_DOCKER.md` for running on Windows + WSL2 without Docker.

## v1.1.1
- **Knowledge base:** `.docx` files are now chunked by bold heading / product / section and table row (127 chunks, was 30 coarse blocks). Chunk titles carry the product name.
- **Retrieval:** product-name aware ranking, query-synonym expansion (zero balance, lounge, minimum balance, ...), query-aware extractive snippets, a "not in the approved KB" coverage gate and a credit-card entity gate (no more debit/family-banking text for credit-card questions).
- **NLU:** premature-withdrawal, fee/charge, "interest on / rate for" and non-personal minimum-balance questions now route correctly; unmatched product questions go to KB search instead of the generic menu; Hindi personal cues (mere/मेरे) added.
- **Card safety:** a generic "block my card" for a customer who holds both a debit and a credit card now asks which one before staging.
- **Language:** digit-only turns (mobile number, OTP) no longer flip the session to Hinglish.
- **Replies:** block confirmation now says "temporarily/permanently blocked"; removed "debit card debit card"; matured FDs no longer show "interest 0.00".
- **Tooling/docs:** ruff clean, `alembic.ini` uses `%(here)s`, README quickstart paths repaired, checklist updated, version 1.1.1.
