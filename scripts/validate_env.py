from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.connection import get_admin_engine, get_readonly_engine
from src.config import settings
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.workers.locks import get_gpu_lock_status


def validate_environment() -> int:
    failures: list[str] = []
    print("=== TerraSQL 2.0 Environment Validation ===")
    print(f"Python: {sys.version.split()[0]}")
    print(f"Worker Mode: {settings.WORKER_MODE}")

    if not settings.LLM_API_KEY or "REPLACE_WITH" in settings.LLM_API_KEY:
        print("[WARN] LLM_API_KEY is missing or placeholder in .env (fallback planner active)")
    else:
        print(f"[OK] LLM_API_KEY configured for provider={settings.LLM_PROVIDER}")

    configured_key = os.getenv("JWT_SECRET_KEY", dotenv_values(".env").get("JWT_SECRET_KEY") or "")
    if configured_key.strip() != settings.JWT_SECRET_KEY:
        print("[WARN] Using a process-local JWT key. Configure a shared key for persistent sessions.")
    else:
        print("[OK] JWT_SECRET_KEY configured")

    try:
        with get_admin_engine().connect() as conn:
            ver = conn.execute(text("SELECT PostGIS_Full_Version();")).scalar()
            rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            print(f"[OK] PostGIS connected ({str(ver)[:45]}...), Alembic revision={rev}")
    except Exception as exc:
        failures.append(f"PostGIS admin connection failed: {exc}")

    try:
        with get_readonly_engine().connect() as conn:
            cnt = conn.execute(text("SELECT COUNT(*) FROM aois;")).scalar()
            print(f"[OK] Read-only DB role operational (visible AOIs={cnt})")
    except Exception as exc:
        failures.append(f"PostGIS read-only role failed: {exc}")

    grass = GrassTopologyCleaner()
    if grass.is_available():
        print(f"[OK] GRASS GIS detected and executable at: {grass.grass_bin}")
    else:
        print(f"[WARN] GRASS GIS unavailable ({grass.grass_bin}); topology cleaner will use Python fallback.")

    gpu_info = get_gpu_lock_status()
    print(f"[INFO] Redis connected={gpu_info.get('redis_connected')} | GPU={gpu_info.get('gpu')}")

    node_bin = shutil.which("node")
    npm_bin = shutil.which("npm")
    print(f"[INFO] Node={node_bin or 'not found'} | npm={npm_bin or 'not found'}")

    if failures:
        for f in failures:
            print(f"[FAIL] {f}")
        return 1

    print("=== Environment Validation Passed ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(validate_environment())
