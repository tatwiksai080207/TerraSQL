#!/usr/bin/env bash
set -euo pipefail

echo "=== Starting TerraSQL 2.0 Stack (Linux) ==="

docker compose up -d postgis redis

.venv/bin/python -m alembic upgrade head
.venv/bin/python scripts/validate_env.py

if [[ "${WORKER_MODE:-embedded}" == "celery" ]]; then
  .venv/bin/celery -A src.workers.celery_app worker --loglevel=info --concurrency=2 -Q cpu &
  .venv/bin/celery -A src.workers.celery_app worker --loglevel=info --concurrency=1 -Q gpu &
fi

.venv/bin/uvicorn src.api.main:app --host 0.0.0.0 --port 8000 &
API_PID=$!

trap "kill $API_PID 2>/dev/null || true" EXIT

cd frontend
npm run dev -- --host 0.0.0.0 --port 5173
