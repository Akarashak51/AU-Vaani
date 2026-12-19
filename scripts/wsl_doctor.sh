#!/usr/bin/env bash
# Checks that everything needed to run AU Vaani locally is in place. Usage: bash scripts/wsl_doctor.sh
cd "$(dirname "$0")/.."
ok(){ echo "  [ OK ] $*"; }; bad(){ echo "  [FAIL] $*"; FAILED=1; }; FAILED=0
echo "Repo root: $PWD"
[ -f backend/app/main.py ] && ok "backend/app/main.py" || bad "backend/app/main.py missing (wrong folder or bad unzip)"
[ -f backend/app/audit/repository.py ] && grep -q on_conflict_do_nothing backend/app/audit/repository.py \
  && ok "v1.1.2 audit fix present" || bad "audit/repository.py is OLD (apply v1.1.2)"
grep -q "await db.commit()" backend/app/api/voice.py && ok "v1.1.2 voice.py fix present" || bad "api/voice.py is OLD"
grep -q speakInBrowser frontend/src/App.jsx && ok "v1.1.2 App.jsx present" || bad "frontend/src/App.jsx is OLD"
[ -d app ] || [ -f app.py ] && bad "stray 'app' in repo root shadows backend/app (move it away)" || ok "no stray app/ in repo root"
[ -d .venv ] && ok ".venv exists" || bad ".venv missing (run scripts/wsl_setup.sh)"
if [ -f .env ]; then
  ok ".env exists"
  P=$(grep '^SERVER_PEPPER_HEX=' .env | cut -d= -f2 | tr -d '\r')
  [ "${#P}" -eq 64 ] && ok "SERVER_PEPPER_HEX is 64 chars" || bad "SERVER_PEPPER_HEX must be 64 hex chars (now ${#P})"
  grep -q '@postgres:' .env && bad "DATABASE_URL still uses host 'postgres' (use localhost)" || ok "DATABASE_URL host ok"
  grep -q '//redis:' .env && bad "REDIS_URL still uses host 'redis' (use localhost)" || ok "REDIS_URL host ok"
else bad ".env missing (cp .env.example .env)"; fi
command -v ffmpeg >/dev/null && ok "ffmpeg installed" || bad "ffmpeg missing: sudo apt install -y ffmpeg"
pg_isready -q && ok "PostgreSQL running" || bad "PostgreSQL not running: sudo service postgresql start"
redis-cli ping 2>/dev/null | grep -q PONG && ok "Redis running" || bad "Redis not running: sudo service redis-server start"
ls data/raw/*.xlsx >/dev/null 2>&1 && ok "official Excel in data/raw/" || bad "no .xlsx in data/raw/"
n=$(ls data/raw/kb/*.docx 2>/dev/null | wc -l); [ "$n" -gt 0 ] && ok "$n KB docx files" || bad "data/raw/kb/ has no .docx"
for r in Rec1 Rec2_Eng Rec3_Eng_Hin; do ls data/raw/Recordings/$r.* >/dev/null 2>&1 && ok "recording $r" || bad "recording $r missing in data/raw/Recordings/"; done
if [ -d .venv ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
  PYTHONPATH="$PWD:$PWD/backend" python - <<'PY' 2>&1 | sed 's/^/  /'
try:
    import app.main; print("[ OK ] backend imports cleanly")
except Exception as e:
    print("[FAIL] backend import error:", type(e).__name__, e)
PY
fi
[ $FAILED -eq 0 ] && echo "All checks passed." || echo "Fix the [FAIL] lines above, then re-run."
exit $FAILED
