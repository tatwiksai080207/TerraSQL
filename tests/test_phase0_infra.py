"""
Automated pytest suite for Phase 0: Core Infrastructure & PostGIS Security.
"""
from __future__ import annotations
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).parent.parent.resolve()))

import pytest
import torch
from openai import OpenAI
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError, DBAPIError
from src.config import settings
from db.connection import get_admin_engine, get_readonly_engine, init_db


@pytest.fixture(scope="session", autouse=True)
def setup_database():
    """Ensure database schema is initialized before running tests."""
    init_db()


def test_cuda_device_available():
    """Verify PyTorch detects NVIDIA GeForce RTX 3050 with CUDA."""
    assert torch.cuda.is_available(), "PyTorch CUDA must be available."
    dev_name = torch.cuda.get_device_name(0)
    assert "RTX 3050" in dev_name or "GeForce" in dev_name, f"Unexpected GPU: {dev_name}"
    total_mem_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    assert total_mem_gb >= 3.5, f"VRAM should be at least 3.5 GB, found {total_mem_gb:.2f} GB"


def test_postgis_extension():
    """Verify PostGIS extension is installed and reports valid version."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        res = conn.execute(text("SELECT PostGIS_Version();")).fetchone()
        assert res is not None, "PostGIS version query returned nothing"
        version_str = str(res[0])
        assert "3." in version_str, f"Expected PostGIS 3.x, got: {version_str}"


def test_schema_tables_exist():
    """Verify all 6 core tables exist in the public schema."""
    expected = {
        "aois",
        "osm_waterways",
        "osm_roads",
        "osm_buildings",
        "vlm_extracted_features",
        "extraction_cache_log",
    }
    engine = get_admin_engine()
    with engine.connect() as conn:
        res = conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';")
        )
        tables = {row[0] for row in res.fetchall()}
        missing = expected - tables
        assert not missing, f"Missing required database tables: {missing}"


def test_gist_indexes_exist():
    """Verify spatial GIST R-Tree indexes are created on geom_utm columns."""
    expected_indexes = {
        "idx_waterways_geom_utm",
        "idx_roads_geom_utm",
        "idx_buildings_geom_utm",
        "idx_vlm_geom_utm",
    }
    engine = get_admin_engine()
    with engine.connect() as conn:
        res = conn.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND indexdef ILIKE '%gist%';")
        )
        existing = {row[0] for row in res.fetchall()}
        missing = expected_indexes - existing
        assert not missing, f"Missing required GIST indexes: {missing}"


def test_readonly_user_permissions():
    """Verify terrasql_reader can SELECT but is rejected on write/mutating statements."""
    ro_engine = get_readonly_engine()
    with ro_engine.connect() as conn:
        # SELECT should pass
        res = conn.execute(text("SELECT count(*) FROM aois;"))
        assert res.scalar() is not None

        # Mutation should fail
        with pytest.raises((ProgrammingError, DBAPIError)):
            conn.execute(text("DELETE FROM aois WHERE aoi_id = 'test_forbidden';"))


def test_llm_ping():
    """Verify LLM client can communicate with configured LLM API provider."""
    assert settings.LLM_API_KEY, "LLM_API_KEY must not be empty"
    client = OpenAI(base_url=settings.LLM_BASE_URL, api_key=settings.LLM_API_KEY)
    response = client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=[{"role": "user", "content": "Respond strictly with: READY"}],
        max_tokens=10,
    )
    assert response.choices[0].message.content is not None
