"""
Phase 0 Smoke Test: Core Infrastructure, PostGIS Schema, Read-Only Role, and LLM Ping.
"""
from __future__ import annotations
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.resolve()))

import torch
from openai import OpenAI
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError, DBAPIError
from src.config import settings
from db.connection import get_admin_engine, get_readonly_engine, init_db, test_connection


REQUIRED_TABLES = [
    "aois",
    "osm_waterways",
    "osm_roads",
    "osm_buildings",
    "vlm_extracted_features",
    "extraction_cache_log",
]

REQUIRED_INDEXES = [
    "idx_waterways_geom_utm",
    "idx_roads_geom_utm",
    "idx_buildings_geom_utm",
    "idx_vlm_geom_utm",
]


def test_gpu_cuda() -> bool:
    print("\n--- 1. Testing GPU & PyTorch CUDA ---")
    if not torch.cuda.is_available():
        print("[FAIL] CUDA is not available in PyTorch.")
        return False
    dev_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    print(f"[PASS] GPU detected: {dev_name} ({vram_gb:.2f} GB VRAM)")
    return True


def test_postgis_and_schema() -> bool:
    print("\n--- 2. Testing PostGIS & Database Schema ---")
    # Ensure tables exist
    init_db()
    conn_info = test_connection()
    if not conn_info["admin_connected"]:
        print(f"[FAIL] Could not connect as admin: {conn_info.get('postgis_version')}")
        return False

    print(f"[PASS] Admin connected. PostGIS version: {conn_info['postgis_version']}")

    engine = get_admin_engine()
    with engine.connect() as conn:
        # Check all required tables
        res = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';"
            )
        )
        existing_tables = {row[0] for row in res.fetchall()}
        missing_tables = [t for t in REQUIRED_TABLES if t not in existing_tables]
        if missing_tables:
            print(f"[FAIL] Missing tables: {missing_tables}")
            return False
        print(f"[PASS] All {len(REQUIRED_TABLES)} required tables exist: {REQUIRED_TABLES}")

        # Check GIST indexes
        res = conn.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND indexdef ILIKE '%gist%';"
            )
        )
        existing_indexes = {row[0] for row in res.fetchall()}
        missing_indexes = [idx for idx in REQUIRED_INDEXES if idx not in existing_indexes]
        if missing_indexes:
            print(f"[FAIL] Missing GIST indexes: {missing_indexes}")
            return False
        print(f"[PASS] All {len(REQUIRED_INDEXES)} spatial GIST indexes exist.")

    return True


def test_readonly_security() -> bool:
    print("\n--- 3. Testing Read-Only Role Permissions ---")
    ro_engine = get_readonly_engine()
    try:
        with ro_engine.connect() as conn:
            # 1. SELECT should succeed
            res = conn.execute(text("SELECT count(*) FROM aois;"))
            count = res.scalar()
            print(f"[PASS] terrasql_reader can SELECT from aois (current rows: {count})")

            # 2. DROP or DELETE should be blocked
            blocked = False
            try:
                conn.execute(text("DELETE FROM aois WHERE aoi_id = 'test_forbidden';"))
            except (ProgrammingError, DBAPIError) as e:
                blocked = True
                print(f"[PASS] terrasql_reader correctly blocked from DELETE: {type(e).__name__}")

            if not blocked:
                print("[FAIL] terrasql_reader was permitted to perform DELETE.")
                return False

    except Exception as e:
        print(f"[FAIL] Read-only verification failed: {e}")
        return False

    return True


def test_llm_ping() -> bool:
    print(f"\n--- 4. Testing LLM API Ping ({settings.LLM_PROVIDER} / {settings.LLM_MODEL}) ---")
    if not settings.LLM_API_KEY:
        print("[FAIL] LLM_API_KEY is not configured in .env.")
        return False

    try:
        client = OpenAI(base_url=settings.LLM_BASE_URL, api_key=settings.LLM_API_KEY)
        response = client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=[{"role": "user", "content": "Respond strictly with the word: READY"}],
            max_tokens=10,
        )
        content = response.choices[0].message.content.strip()
        print(f"[PASS] LLM ping successful. Model response: '{content}'")
        return True
    except Exception as e:
        print(f"[FAIL] LLM ping failed: {e}")
        return False


def run_smoke_test() -> bool:
    print("=================================================================")
    print("            TERRASQL PHASE 0 INFRASTRUCTURE SMOKE TEST           ")
    print("=================================================================")

    tests = [
        test_gpu_cuda,
        test_postgis_and_schema,
        test_readonly_security,
        test_llm_ping,
    ]

    all_passed = True
    for test in tests:
        if not test():
            all_passed = False

    print("\n=================================================================")
    if all_passed:
        print("[SUCCESS] ALL PHASE 0 INFRASTRUCTURE SMOKE TESTS PASSED!")
    else:
        print("[FAIL] ONE OR MORE PHASE 0 CHECKS FAILED.")
    print("=================================================================\n")
    return all_passed


if __name__ == "__main__":
    success = run_smoke_test()
    sys.exit(0 if success else 1)
