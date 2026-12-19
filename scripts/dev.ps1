param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("up", "down", "logs", "migrate", "seed-dev", "seed-official", "reset-bank", "reset-bank-dev", "verify", "test", "benchmark")]
    [string]$Task
)

$ErrorActionPreference = "Stop"

switch ($Task) {
    "up"            { docker compose up --build -d }
    "down"          { docker compose down }
    "logs"          { docker compose logs -f backend }
    "migrate"       { docker compose exec backend alembic -c /app/backend/alembic.ini upgrade head }
    "seed-dev"      { docker compose exec backend python -m data.ingestion.run_all --dev-seed --reset --embed-mode mock }
    "seed-official" { docker compose exec backend python -m data.ingestion.run_all --reset --embed-mode mock }
    "reset-bank"     { docker compose exec backend python -m data.ingestion.run_all --reset-bank-only }
    "reset-bank-dev" { docker compose exec backend python -m data.ingestion.run_all --dev-seed --reset-bank-only }
    "verify"        { docker compose exec backend python -m data.ingestion.verify_all }
    "test"          { docker compose exec backend pytest /app/backend/tests -v }
    "benchmark"     { docker compose exec backend python /app/benchmarks/run_benchmark.py --mode offline }
}
