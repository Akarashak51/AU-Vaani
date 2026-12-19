# 13 - Run AU Vaani on Windows 11 + WSL2 (Ubuntu), without Docker

Everything below runs **inside Ubuntu (WSL)**, never in PowerShell. The prompt must look like
`yourname@PCNAME:~/au-vaani$`. If you see `PS C:\...>` you are in PowerShell - open the **Ubuntu** terminal instead.

## 0. Folder layout (what must exist)
```
~/au-vaani/
  .env                      <- your settings (never commit / zip this)
  backend/app/main.py       <- FastAPI app
  frontend/                 <- React app
  data/raw/*.xlsx           <- official Excel workbook
  data/raw/kb/*.docx        <- the 3 Knowledge Base docx files
  data/raw/Recordings/      <- Rec1.m4a, Rec2_Eng.m4a, Rec3_Eng_Hin.m4a
  scripts/wsl_setup.sh  wsl_start.sh  wsl_doctor.sh
```
Run commands from `~/au-vaani` (the repo root): the backend reads `.env` from the current folder.

## 1. Install WSL2 + Ubuntu (once, in an *Administrator* PowerShell)
```powershell
wsl --install -d Ubuntu-24.04
```
Restart if asked, open "Ubuntu 24.04" from the Start menu and create a Linux username and password.

## 2. Open the project in VS Code, connected to Ubuntu
1. VS Code -> Extensions (`Ctrl+Shift+X`) -> install **WSL** (Microsoft).
2. In the Ubuntu terminal: `cd ~/au-vaani && code .`
3. Bottom-left of VS Code must say **WSL: Ubuntu-24.04**. Use the VS Code terminal (`Ctrl+\``).

## 3. Put the project in Ubuntu's home folder
Copy the zip into Ubuntu (drag it into the VS Code file list, or `cp /mnt/c/Users/<you>/Downloads/<zip> ~`), then:
```bash
cd ~
unzip au-vaani-v1_1_2-full.zip -d au-vaani      # creates ~/au-vaani
cd ~/au-vaani
ls                                              # you must see backend  frontend  data  scripts ...
```
If `ls` shows only one folder (e.g. `au-vaani-v1_1_2`), move its contents up one level.

## 4. One-time setup (installs everything)
```bash
cd ~/au-vaani
bash scripts/wsl_setup.sh
```
It installs PostgreSQL + pgvector, Redis, ffmpeg, Node 20, creates the DB role/database, a Python venv with all
dependencies, a ready `.env` (hosts = localhost, random 64-hex pepper) and runs `npm install`.

## 5. Add the hackathon data files
Copy from the "Hackathon Final" bundle (adjust the source path):
```bash
cd ~/au-vaani
mkdir -p data/raw/kb data/raw/Recordings
cp "/path/to/Hackathon Final/Usecase 3_BharatVoice/"*.xlsx data/raw/
cp "/path/to/Hackathon Final/Usecase 3_BharatVoice/Knowledge Base/"*.docx data/raw/kb/
cp "/path/to/Hackathon Final/Usecase 3_BharatVoice/"*Recording*/* data/raw/Recordings/   # then rename, see below
ls data/raw data/raw/kb data/raw/Recordings
```
The three recordings must be named exactly `Rec1.m4a`, `Rec2_Eng.m4a`, `Rec3_Eng_Hin.m4a`.
Also copy `Test Cases.docx` into `data/raw/` if you want to run the official test-case benchmark.

## 6. Create tables and load data
```bash
cd ~/au-vaani
source .venv/bin/activate
export PYTHONPATH=$PWD:$PWD/backend
alembic -c backend/alembic.ini upgrade head                      # 3 migrations
python -m data.ingestion.run_all --reset --embed-mode mock       # Excel + rates + KB
python -m data.ingestion.verify_all                              # expect 8/8 ETL checks PASS
```
Expected: 100 customers, 177 savings accounts, 79 debit cards, 82 credit cards, 67 FDs, 52 loans,
1742 transactions, 199 official rates, ~127 KB chunks.

## 7. Check the environment
```bash
bash scripts/wsl_doctor.sh
```
Every line must be `[ OK ]`. Each `[FAIL]` line tells you the exact fix.

## 8. Run (two terminals)
Terminal 1 - backend:
```bash
cd ~/au-vaani
bash scripts/wsl_start.sh
```
(equivalent manual form:
`source .venv/bin/activate; export PYTHONPATH=$PWD:$PWD/backend; python -m uvicorn app.main:app --app-dir backend --port 8000`)

Terminal 2 - frontend:
```bash
cd ~/au-vaani/frontend
npm run dev
```
Open **http://localhost:5173** in **Microsoft Edge or Google Chrome** (NOT the VS Code built-in browser, NOT the
172.x.x.x network address - both break the microphone and `crypto.randomUUID`).

## 9. Free demo mode (no AWS)
1. Tick **Offline Mock Audio (dev)** -> click **Start Call** -> allow the microphone.
2. The chat shows "Free voice mode ON" and you hear "Voice check". Speak, or type, or use the quick prompts.
3. Optional - real transcripts of the three sample recordings, offline and free:
   ```bash
   source .venv/bin/activate && pip install faster-whisper
   printf '\nLOCAL_STT=whisper\nLOCAL_WHISPER_MODEL=small\n' >> .env     # use "base" on slow PCs
   ```
   Restart the backend. The first sample click downloads the model (~460 MB, once).

Demo customers: `7107420369` (CIF100001, debit card ending 3257) and `8445662585` (holds both a debit and a
credit card -> the agent asks which one). The OTP is shown in the simulated-SMS panel.

## 10. After every Windows restart
```bash
cd ~/au-vaani && bash scripts/wsl_start.sh        # terminal 1
cd ~/au-vaani/frontend && npm run dev             # terminal 2
```

## 11. Later: real AWS (when credits arrive)
In the backend terminal, before starting uvicorn:
```bash
export AWS_ACCESS_KEY_ID=...  AWS_SECRET_ACCESS_KEY=...  AWS_DEFAULT_REGION=ap-south-1   # + AWS_SESSION_TOKEN if given
```
In `.env`: `USE_BEDROCK_LLM=true`, `KB_EMBED_MODE=bedrock`, then
`python -m data.ingestion.run_all --reset --embed-mode bedrock`. Untick Offline Mock Audio. Transcribe needs a paid AWS
plan; see `docs/11_AWS_FREE_TIER_SETUP.md`. Never put keys in the repo or in a zip.

## 12. Tests and quality gates
```bash
source .venv/bin/activate; export PYTHONPATH=$PWD:$PWD/backend
pytest backend/tests -q                       # 106 pass (integration tests need Postgres + Redis running)
python benchmarks/run_benchmark.py --mode offline
python benchmarks/run_official_test_cases.py --docx "data/raw/Test Cases.docx"
ruff check backend data benchmarks
```

## 13. Troubleshooting
| Symptom | Cause / fix |
|---|---|
| `No module named 'fastapi'` / `python: command not found` | venv not active: `source .venv/bin/activate` |
| `Could not import module "app.main"` | wrong folder or stray `app/` in repo root: `bash scripts/wsl_doctor.sh` |
| `connection refused` (5432 / 6379) | `sudo service postgresql start; sudo service redis-server start` |
| `SERVER_PEPPER_HEX` error | must be exactly 64 hex characters |
| DB host `postgres` / `redis` not found | in `.env` use `localhost` |
| Supervisor WS `403` | `DEMO_SUPERVISOR_TOKEN` in `.env` must match what the UI sends (default `change-me-supervisor-token`) |
| `crypto.randomUUID is not a function` | open `http://localhost:5173`, not the IP address |
| No voice / mic silent | use Edge/Chrome, allow the mic, check Windows volume; see on-screen "Voice error" text |
| Sample audio `HTTP 500` | old files - re-extract v1.1.2, restart backend, hard-refresh (Ctrl+Shift+R) |
