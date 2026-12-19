#!/usr/bin/env bash
# Starts PostgreSQL + Redis and runs the BACKEND in the foreground. Usage: bash scripts/wsl_start.sh
# (open a second terminal and run:  cd frontend && npm run dev)
set -e
cd "$(dirname "$0")/.."
sudo service postgresql start
sudo service redis-server start
# shellcheck disable=SC1091
source .venv/bin/activate
export PYTHONPATH="$PWD:$PWD/backend"
echo "Backend on http://127.0.0.1:8000  (run from repo root so .env is read)"
exec python -m uvicorn app.main:app --app-dir backend --port 8000
