$ErrorActionPreference = "Stop"

Write-Host "=== Starting TerraSQL 2.0 Local Development Stack (Windows) ==="

# 1. Start PostgreSQL/PostGIS and Redis containers
docker compose up -d postgis redis

# 2. Apply database schema migrations
.venv\Scripts\python.exe -m alembic upgrade head

# 3. Validate backend runtime environment
.venv\Scripts\python.exe scripts\validate_env.py

# 4. Launch FastAPI Backend (port 8000) in a new terminal window
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd c:\Projects\GIS; .venv\Scripts\uvicorn.exe src.api.main:app --host 127.0.0.1 --port 8000 --reload"

# 5. Launch Celery solo worker on Windows (when WORKER_MODE=celery) or skip if embedded
if ($env:WORKER_MODE -eq "celery") {
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd c:\Projects\GIS; .venv\Scripts\celery.exe -A src.workers.celery_app worker --loglevel=info --pool=solo -Q cpu,gpu"
}

# 6. Launch Vite React Dev Server (port 5173)
Set-Location frontend
npm run dev
