#!/usr/bin/env bash
# One-time setup for running AU Vaani on Ubuntu (WSL2) WITHOUT Docker.
# Usage (from the repo root):  bash scripts/wsl_setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

echo "==> 1/7 System packages (needs sudo)"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip build-essential libpq-dev \
  postgresql postgresql-contrib redis-server ffmpeg curl unzip git
# pgvector extension package name depends on the PostgreSQL major version
PGV="$(ls /usr/lib/postgresql | sort -V | tail -1)"
sudo apt-get install -y "postgresql-${PGV}-pgvector" || echo "!! pgvector package not found for PG ${PGV}"

echo "==> 2/7 Node.js (for the frontend)"
if ! command -v node >/dev/null 2>&1 || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 18 ]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
node -v && npm -v

echo "==> 3/7 Start PostgreSQL and Redis"
sudo service postgresql start
sudo service redis-server start

echo "==> 4/7 Database role + database + extensions"
sudo -u postgres psql -v ON_ERROR_STOP=1 <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auv') THEN
    CREATE ROLE auv LOGIN PASSWORD 'auv_local_pass';
  END IF;
END $$;
SQL
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='au_vaani'" | grep -q 1 \
  || sudo -u postgres createdb -O auv au_vaani
sudo -u postgres psql -d au_vaani -c "CREATE EXTENSION IF NOT EXISTS vector;" \
  -c "CREATE EXTENSION IF NOT EXISTS pgcrypto;" || true

echo "==> 5/7 Python virtualenv + dependencies"
[ -d .venv ] || python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -e "backend[voice,dev]" || pip install -e "backend[dev]"

echo "==> 6/7 .env file (created only if missing)"
if [ ! -f .env ]; then
  cp .env.example .env
  PEPPER="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
  sed -i "s#^SERVER_PEPPER_HEX=.*#SERVER_PEPPER_HEX=${PEPPER}#" .env
  sed -i "s#@postgres:#@localhost:#; s#//redis:#//localhost:#" .env
  echo "created .env (hosts set to localhost, random 64-hex pepper)"
else
  echo ".env already exists - left untouched"
fi

echo "==> 7/7 Frontend dependencies"
( cd frontend && npm install )

mkdir -p data/raw/kb data/raw/Recordings
echo
echo "Setup finished. NEXT:"
echo "  1. Copy the hackathon files into data/raw/ (see docs/13_RUN_LOCAL_WSL_NO_DOCKER.md, step 5)"
echo "  2. bash scripts/wsl_doctor.sh"
