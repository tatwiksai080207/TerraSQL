from __future__ import annotations
import sys
from pathlib import Path
import pytest
from sqlalchemy import text

# Ensure project root is in python path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_readonly_engine
from src.agent.sql_guard import SQLGuard
from src.agent.query_planner import QueryPlanner
from src.agent.sql_generator import SQLGenerator
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.agent.orchestrator import GeoAgentOrchestrator


def test_sql_guard_adversarial_suite():
    """Verify SQLGuard against 12+ adversarial cases, injection attempts, and valid CTE queries."""
    adversarial_cases = [
        # 1. DDL Drop Table
        ("DROP TABLE aois;", "Disallowed statement or expression"),
        # 2. DML Delete
        ("DELETE FROM osm_roads WHERE id > 0;", "Disallowed statement or expression"),
        # 3. Multi-statement SQL Injection
        ("SELECT * FROM aois; DROP TABLE osm_waterways;", "Exactly one query statement is allowed"),
        # 4. DML Insert
        ("INSERT INTO osm_buildings (aoi_id) VALUES ('fake');", "Disallowed statement or expression"),
        # 5. DML Update
        ("UPDATE osm_waterways SET name = 'hacked';", "Disallowed statement or expression"),
        # 6. Access to non-whitelisted table
        ("SELECT * FROM secret_passwords;", "not in the whitelist of permitted tables"),
        # 7. Metric ST_DWithin mistakenly executed on geographic geom_4326
        ("SELECT * FROM aois WHERE ST_DWithin(geom_4326, ST_Point(0,0), 500);", "cannot be executed on geographic coordinates 'geom_4326'"),
        # 8. Metric ST_Distance executed on geom_4326
        ("SELECT * FROM osm_roads WHERE ST_Distance(geom_4326, ST_Point(0,0)) < 100;", "cannot be executed on geographic coordinates 'geom_4326'"),
        # 9. Metric ST_Area executed on geom_4326
        ("SELECT * FROM osm_buildings WHERE ST_Area(geom_4326) > 500;", "cannot be executed on geographic coordinates 'geom_4326'"),
        # 10. Metric ST_Buffer executed on geom_4326
        ("SELECT * FROM osm_waterways WHERE ST_Buffer(geom_4326, 10) IS NOT NULL;", "cannot be executed on geographic coordinates 'geom_4326'"),
        # 11. DDL Truncate
        ("TRUNCATE TABLE osm_buildings;", "Disallowed statement or expression"),
        # 12. DDL Alter Table
        ("ALTER TABLE aois ADD COLUMN hacked TEXT;", "Disallowed statement or expression"),
    ]

    for sql, expected_substr in adversarial_cases:
        is_valid, err = SQLGuard.validate_postgis_sql(sql)
        assert not is_valid, f"Adversarial query unexpectedly passed validation: '{sql}'"
        assert err is not None, f"Expected error message for: '{sql}'"
        print(f"[SQLGuard Blocked] '{sql[:40]}...' -> {err[:60]}...")

    # Valid Test 1: Simple SELECT with geom_utm
    valid_query_1 = (
        "SELECT id, aoi_id, class_label, ST_AsGeoJSON(geom_4326) AS geojson "
        "FROM vlm_extracted_features "
        "WHERE aoi_id = 'houston_tanks' AND class_label = 'storage tank';"
    )
    is_valid, err = SQLGuard.validate_postgis_sql(valid_query_1)
    assert is_valid, f"Valid simple query failed: {err}"

    # Valid Test 2: Complex CTE join using ST_DWithin and ST_Buffer on geom_utm
    valid_query_2 = (
        "WITH water_buffer AS ("
        "  SELECT ST_Buffer(geom_utm, 500) AS bgeom "
        "  FROM osm_waterways "
        "  WHERE aoi_id = 'houston_tanks'"
        ") "
        "SELECT v.id, v.aoi_id, ST_AsGeoJSON(v.geom_4326) AS geojson "
        "FROM vlm_extracted_features v, water_buffer b "
        "WHERE v.aoi_id = 'houston_tanks' "
        "  AND ST_Intersects(v.geom_utm, b.bgeom);"
    )
    is_valid, err = SQLGuard.validate_postgis_sql(valid_query_2)
    assert is_valid, f"Valid CTE query failed: {err}"


def test_query_planner_decomposition():
    """Verify QueryPlanner decomposes queries and accurately checks database feature cache."""
    planner = QueryPlanner()
    plan = planner.plan("Find all storage tanks within 500 meters of waterways", aoi_id="houston_tanks")

    assert plan.aoi_id == "houston_tanks"
    assert "osm_waterways" in plan.known_osm_layers
    assert any("tank" in t.lower() for t in plan.unmapped_vlm_targets)
    # Storage tanks were already ingested for houston_tanks in Phase 3
    assert plan.requires_vlm is False, "Expected cache hit for houston_tanks storage tanks."
    print(f"\nQuery plan verified: OSM={plan.known_osm_layers}, VLM={plan.unmapped_vlm_targets}, Cache hit={not plan.requires_vlm}")


def test_spatial_association_miner():
    """Verify SpatialAssociationRuleMiner computes valid Module 1 spatial rules with support and confidence."""
    miner = SpatialAssociationRuleMiner()
    rules = miner.mine_rules(
        aoi_id="houston_tanks",
        target_label="storage tank",
        reference_layers=["osm_waterways", "osm_roads"],
        distance_meters=500.0,
    )

    assert len(rules) > 0, "Expected spatial association rules to be mined."
    for r in rules:
        assert r.antecedent == "storage tank"
        assert 0.0 <= r.support_pct <= 100.0
        assert 0.0 <= r.confidence_pct <= 100.0
        assert len(r.interpretation) > 0
        print(f"Mined Rule: {r.interpretation}")


def test_end_to_end_orchestrator_query():
    """Verify end-to-end neuro-symbolic query execution on houston_tanks storage tanks near waterways."""
    orchestrator = GeoAgentOrchestrator()
    resp = orchestrator.execute(
        user_query="Find all storage tanks within 500 meters of waterways",
        aoi_id="houston_tanks",
    )

    print(f"\nOrchestrator Query: '{resp.query}'")
    print(f"Generated SQL:\n{resp.sql}")
    print(f"Execution Latency: {resp.execution_time_ms} ms")
    print(f"Result Rows: {resp.row_count}")

    # (a) Cache hit verification
    assert resp.plan.requires_vlm is False, "Expected cache hit for existing Phase 3 tanks."

    # (b) Valid PostGIS SQL using geom_utm and filtering by aoi_id
    assert "houston_tanks" in resp.sql
    assert "geom_utm" in resp.sql
    is_valid, err = SQLGuard.validate_postgis_sql(resp.sql)
    assert is_valid, f"Generated SQL failed SQLGuard: {err}"

    # (c) Real GeoJSON output
    assert resp.row_count > 0, f"Expected results for storage tanks near waterways, got {resp.row_count}"
    assert resp.geojson["type"] == "FeatureCollection"
    assert len(resp.geojson["features"]) == resp.row_count

    # (d) Spatial Association Rules
    assert len(resp.association_rules) > 0
    print(f"Association Rules ({len(resp.association_rules)}):")
    for rule in resp.association_rules:
        print(f" - {rule.interpretation}")
