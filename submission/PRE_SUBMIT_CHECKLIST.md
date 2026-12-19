# Pre-Submission & Cleanup Checklist (Due: 20 Dec 2026, 11:59 PM IST)

Aim to submit by **9:00 PM IST** on Sunday, 20 December 2026 (3-hour safety buffer).

## 1. Repository & Data Hygiene
- [ ] Extract `au-vaani-v1_1_2-full.zip` into your local Git repo and push to GitHub.
- [ ] Open your GitHub repo link in an **incognito window** to confirm judges can view it (or verify collaborator invite if private).
- [ ] Confirm **zero** `.env`, `*.pem`, `*.key`, `secrets.local.json`, `*.tfstate`, `dump.rdb`, `.ruff_cache/`, or `node_modules/` files are tracked in Git.
- [ ] Confirm `data/processed/rates_2026_04_23.json` (199 official rows) IS committed.
- [ ] Place official `Inbound_Voice_Agent_Dummy_Data.xlsx` in `data/raw/` and the 3 `.docx` KBs (`Assets_KB.docx`, `CASA+TD KB.docx`, `MF HI LI 3IN1 KB.docx`) in `data/raw/kb/` before running local/AWS demo.
- [ ] *(Optional audio replay)* Convert `Rec1.m4a`, `Rec2_Eng.m4a`, `Rec3_Eng_Hin.m4a` to 16 kHz mono `.wav` via `ffmpeg -i Rec1.m4a -ar 16000 -ac 1 data/raw/Rec1.wav`.

## 2. Local Verification (no Docker: Windows 11 + WSL2; see docs/13_RUN_LOCAL_WSL_NO_DOCKER.md)
- [ ] `bash scripts/wsl_doctor.sh` -> every line `[ OK ]`.
- [ ] `alembic -c backend/alembic.ini upgrade head` -> migrations `0001` -> `0003` applied.
- [ ] `python -m data.ingestion.run_all --reset --embed-mode mock` then `python -m data.ingestion.verify_all` -> 8/8 PASS.
- [ ] `bash scripts/wsl_start.sh` + `npm run dev` -> `GET http://localhost:8000/api/v1/ready` returns `status: "ready"`, `data_mode: "OFFICIAL"`.
- [ ] `pytest backend/tests -q` -> 106 passed (Postgres + Redis running).
- [ ] `python benchmarks/run_benchmark.py --mode offline` -> 30/30 PASS.
- [ ] `python infra/scripts/load_smoke_test.py --base-url http://localhost:8000 --concurrency 12` -> 12/12 PASS.
- [ ] Browser (Edge/Chrome, `http://localhost:5173`): voice check heard, Rec1/Rec2/Rec3 each answer, OTP + card block works, Handoff / Audit Explorer / Analytics load (tokens in `.env` = `change-me-supervisor-token` / `change-me-admin-token`).

## 3. Demo Video, Pitch Deck & Portal
- [ ] Record 4:30 min 1080p demo following `submission/DEMO_VIDEO_SCRIPT.md`; confirm clear audio and readable text.
- [ ] Update pitch deck per `submission/FINAL_PITCH_DECK_CHANGELOG.md` and export as 16:9 `.pdf` (< 50 MB).
- [ ] Paste Title, Theme, Team Synopsis, and Full Description from `submission/PORTAL_SUBMISSION.md`.
- [ ] Replace `TODO_ADD_PUBLIC_OR_SHARED_GITHUB_URL` and `TODO_ADD_DEMO_VIDEO_URL` in `submission/PORTAL_SUBMISSION.md`.
- [ ] Submit and verify confirmation email / dashboard status.

## 4. AUreka AWS Sandbox Cost Safety (Searce-Managed)
- [ ] Check `Team-Budget-100USD` in Billing & Cost Management twice daily (treat **$90** as hard stop; billing lags several hours).
- [ ] Stop EC2 & RDS after every dev/demo session: `./infra/scripts/stop_env.sh <EC2_ID> <RDS_ID> ap-south-1` (remember RDS auto-restarts after 7 consecutive days).
- [ ] After final evaluation ends, run `cd infra/terraform && terraform destroy` and confirm zero lingering EC2, EBS, EIP, RDS, ElastiCache, or CloudFront resources.
