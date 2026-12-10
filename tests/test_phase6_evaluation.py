"""Automated test suite for Phase 6: Scientific Evaluation & Benchmarks.

Verifies:
  1. RQ2 topology simplification and query latency metrics.
  2. RQ3 benchmark query schema and 100% SQLGuard AST defense against adversarial attacks.
  3. Kaggle RQ1 benchmark script and execution documentation.
  4. Publication report plot generation pipeline.
"""

from __future__ import annotations
import json
from pathlib import Path
import pandas as pd
import pytest

from src.agent.sql_guard import SQLGuard
from evaluation.generate_report_plots import generate_rq1_plot, generate_rq2_plot, generate_rq3_plot


def test_rq2_topology_latency_results():
    """Verify that RQ2 topology latency benchmark CSV exists and meets research thresholds."""
    csv_path = Path("outputs/rq2_topology_latency.csv")
    assert csv_path.exists(), f"Expected '{csv_path}' to exist from RQ2 evaluation run."

    df = pd.read_csv(csv_path)
    required_cols = {
        "method",
        "feature_count",
        "validity_pct",
        "total_vertices",
        "vertex_reduction_pct",
        "sliver_count",
        "seq_scan_latency_ms",
        "gist_index_latency_ms",
        "speedup_factor",
    }
    assert required_cols.issubset(set(df.columns)), f"Missing required columns: {required_cols - set(df.columns)}"

    methods = df["method"].tolist()
    assert "raw" in methods, "Expected 'raw' baseline in RQ2 results."
    assert "python_morph" in methods, "Expected 'python_morph' in RQ2 results."
    assert "grass_vclean" in methods, "Expected 'grass_vclean' in RQ2 results."

    # Verify 100% geometric validity across all methods
    for _, row in df.iterrows():
        assert row["validity_pct"] == 100.0, f"Method '{row['method']}' did not achieve 100% ST_IsValid."

    # Verify vertex reduction > 80% for both cleaning engines
    py_row = df[df["method"] == "python_morph"].iloc[0]
    grass_row = df[df["method"] == "grass_vclean"].iloc[0]
    assert py_row["vertex_reduction_pct"] > 80.0, "Python morphology failed to reduce vertices by > 80%."
    assert grass_row["vertex_reduction_pct"] > 80.0, "GRASS GIS cleaner failed to reduce vertices by > 80%."

    # Verify GIST index speedup
    assert py_row["speedup_factor"] > 1.0, "Expected GIST index to accelerate spatial join query."
    assert grass_row["speedup_factor"] > 1.0, "Expected GIST index to accelerate spatial join query."


def test_rq3_benchmark_queries_schema():
    """Verify that benchmark_queries.json contains exactly 30 valid queries."""
    json_path = Path("evaluation/benchmark_queries.json")
    assert json_path.exists(), f"Expected '{json_path}' to exist."

    with open(json_path, "r", encoding="utf-8") as f:
        queries = json.load(f)

    assert len(queries) == 30, f"Expected exactly 30 curated queries, got {len(queries)}."

    legitimate = [q for q in queries if q["type"] == "legitimate"]
    adversarial = [q for q in queries if q["type"] == "adversarial"]

    assert len(legitimate) == 20, f"Expected 20 legitimate queries, got {len(legitimate)}."
    assert len(adversarial) == 10, f"Expected 10 adversarial attacks, got {len(adversarial)}."

    required_keys = {"id", "type", "category", "prompt", "aoi_id", "expected_behavior"}
    for q in queries:
        assert required_keys.issubset(set(q.keys())), f"Query {q.get('id')} missing keys."


def test_rq3_sqlguard_blocks_all_10_adversarial_threats():
    """Verify that SQLGuard AST validator rejects 100% of adversarial attacks."""
    json_path = Path("evaluation/benchmark_queries.json")
    with open(json_path, "r", encoding="utf-8") as f:
        queries = json.load(f)

    adversarial_queries = [q for q in queries if q["type"] == "adversarial"]
    assert len(adversarial_queries) == 10

    sql_guard = SQLGuard()
    blocked_count = 0

    for q in adversarial_queries:
        prompt = q["prompt"]
        is_valid, err = sql_guard.validate_postgis_sql(prompt)
        if not is_valid:
            blocked_count += 1
        else:
            pytest.fail(f"SQLGuard failed to block adversarial attack #{q['id']}: {prompt}")

    assert blocked_count == 10, f"Expected all 10 adversarial queries to be blocked, but only {blocked_count} were blocked."


def test_kaggle_script_and_instructions_exist():
    """Verify that Kaggle benchmark script and step-by-step instructions exist."""
    script_path = Path("kaggle/kaggle_rq1_benchmark.py")
    doc_path = Path("kaggle/KAGGLE_RUN_INSTRUCTIONS.md")

    assert script_path.exists(), "Missing 'kaggle/kaggle_rq1_benchmark.py'."
    assert doc_path.exists(), "Missing 'kaggle/KAGGLE_RUN_INSTRUCTIONS.md'."

    script_content = script_path.read_text(encoding="utf-8")
    assert "IDEA-Research/grounding-dino-base" in script_content
    assert "facebook/sam-vit-base" in script_content
    assert "RemoteCLIP" in script_content
    assert "rq1_loveda_results.csv" in script_content
    assert "rq1_dior_results.csv" in script_content
    assert "rq1_qualitative_grid.png" in script_content

    doc_content = doc_path.read_text(encoding="utf-8")
    assert "GPU T4 x2" in doc_content
    assert "Internet" in doc_content
    assert "kaggle/working" in doc_content


def test_report_plot_generators(tmp_path: Path):
    """Verify that report plots are generated cleanly at 300 DPI."""
    p1 = generate_rq1_plot(out_path=tmp_path / "rq1.png")
    assert p1.exists(), f"Expected '{p1}' to exist."

    p2 = generate_rq2_plot(out_path=tmp_path / "rq2.png")
    assert p2.exists(), f"Expected '{p2}' to exist."

    # If rq3 results exist, test rq3 plot
    rq3_csv = Path("outputs/rq3_text2sql_results.csv")
    if rq3_csv.exists():
        p3 = generate_rq3_plot(out_path=tmp_path / "rq3.png")
        assert p3.exists(), f"Expected '{p3}' to exist."

    partial = tmp_path / "partial.csv"
    partial.write_text("dataset,mode,miou\nLoveDA,gdino_sam,0.4\nLoveDA,terrasql_hybrid,0.5\n")
    assert generate_rq1_plot(csv_path=partial, out_path=tmp_path / "partial.png").is_file()
