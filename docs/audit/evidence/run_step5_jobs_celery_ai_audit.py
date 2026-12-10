from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict

from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from db.connection import get_admin_engine
from src.agent.llm_client import LLMClient
from src.agent.query_planner import QueryPlanner
from src.agent.sql_generator import SQLGenerator
from src.agent.terra_ai import TerraAIAssistant
from src.api.main import app
from src.config import settings
from src.ingestion.aoi_service import create_aoi_record_pending, run_aoi_ingestion_job
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.geocoder import geocode_query
from src.ingestion.stac_search import search_stac_scenes
from src.workers.job_store import create_job, get_job, request_cancel_job
from src.workers.locks import GPULockTimeoutError, acquire_gpu_lock

client = TestClient(app, raise_server_exceptions=False)


def run_step5_audit() -> None:
    out: Dict[str, Any] = {"redis_gpu_lock": {}, "celery_solo": {}, "terra_ai_llm": {}, "global_aoi_e2e": {}}
    eng = get_admin_engine()
    celery_proc = None
    global_aoi_id = "audit_santiago_chile"
    conv_id = None
    test_job_id = None

    try:
        # 1. GPU Lock Contention via Redis
        print("=== 1. Testing Distributed GPU Lock Contention (Redis) ===")
        worker2_error = None
        hold_ready = threading.Event()
        release_go = threading.Event()

        def holder_thread() -> None:
            with acquire_gpu_lock(holder_id="audit_holder_1", timeout_seconds=5):
                hold_ready.set()
                release_go.wait(timeout=3.0)

        t1 = threading.Thread(target=holder_thread)
        t1.start()
        hold_ready.wait(timeout=3.0)

        try:
            with acquire_gpu_lock(holder_id="audit_contender_2", timeout_seconds=1):
                pass
        except GPULockTimeoutError as exc:
            worker2_error = str(exc)
        finally:
            release_go.set()
            t1.join(timeout=5.0)

        # Verify lock released afterward
        reacquired = False
        with acquire_gpu_lock(holder_id="audit_holder_3", timeout_seconds=2):
            reacquired = True

        # Verify Job cancellation
        j = create_job("aoi_ingestion", aoi_id="houston_tanks", project_id="proj_terrasql_demo", user_id=None, queue_name="cpu", params={})
        test_job_id = j["id"]
        request_cancel_job(test_job_id)
        cancelled_job = get_job(test_job_id)

        out["redis_gpu_lock"] = {
            "contention_blocked_error": worker2_error,
            "lock_reacquired_after_release": reacquired,
            "job_cancel_status": cancelled_job["status"] if cancelled_job else None,
        }

        # 2. Real Celery Worker (celery -P solo) test on Windows against Redis broker
        print("=== 2. Testing Standalone Celery Worker (celery -P solo) ===")
        celery_cmd = [
            sys.executable, "-m", "celery", "-A", "src.workers.celery_app",
            "worker", "--loglevel=info", "--pool=solo", "-Q", "cpu,gpu",
        ]
        celery_log = open("docs/audit/logs/celery_solo_audit.log", "w", encoding="utf-8")
        celery_proc = subprocess.Popen(
            celery_cmd, stdout=celery_log, stderr=subprocess.STDOUT, text=True,
        )
        # Wait up to 8s for Celery worker ready
        time.sleep(6.0)
        from src.workers.celery_app import celery_app
        ping_res = None
        try:
            ping_res = celery_app.control.ping(timeout=4.0)
        except Exception as exc:
            ping_res = f"ping_error: {exc}"

        # Dispatch real ingestion job directly through Celery task
        celery_job_id = None
        celery_aoi_id = "audit_celery_tmp"
        celery_job_status = None
        try:
            reg_c = create_aoi_record_pending(
                aoi_id=celery_aoi_id, name="Celery Tmp AOI", bbox_4326=[-95.105, 29.718, -95.100, 29.722],
                project_id="proj_terrasql_demo", source_type="osm_only",
            )
            cj = create_job(
                "aoi_ingestion", aoi_id=celery_aoi_id, project_id="proj_terrasql_demo",
                user_id=None, queue_name="cpu",
                params={"bbox_4326": reg_c["bbox_4326"], "utm_epsg": reg_c["utm_epsg"], "imagery_source": "osm_only", "ingest_osm": False},
            )
            celery_job_id = cj["id"]
            async_r = celery_app.send_task("src.workers.tasks.run_aoi_ingestion_task", args=[celery_job_id], queue="cpu")
            res_val = async_r.get(timeout=20)
            celery_job_status = {"worker_return": res_val, "db_status": get_job(celery_job_id)["status"], "aoi_status": None}
            with eng.connect() as conn:
                celery_job_status["aoi_status"] = conn.execute(text("SELECT status FROM aois WHERE aoi_id = :a;"), {"a": celery_aoi_id}).scalar()
        except Exception as exc:
            celery_job_status = {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            if celery_proc and celery_proc.poll() is None:
                celery_proc.terminate()
                try:
                    celery_proc.wait(timeout=5)
                except Exception:
                    celery_proc.kill()
            try:
                celery_log.close()
            except Exception:
                pass
            with eng.begin() as conn:
                if celery_job_id:
                    conn.execute(text("DELETE FROM jobs WHERE id = :j;"), {"j": celery_job_id})
                conn.execute(text("DELETE FROM aois WHERE aoi_id = :a;"), {"a": celery_aoi_id})

        out["celery_solo"] = {"ping": str(ping_res), "job_result": celery_job_status}

        # 3. Live Groq LLM & Multi-turn Terra AI Journey + Bad Key Behavior
        print("=== 3. Testing Live Groq LLM + Multi-Turn Terra AI + Error Resilience ===")
        assistant = TerraAIAssistant()
        turn1 = assistant.handle_turn("How many storage tanks are in houston_tanks?", aoi_id="houston_tanks")
        conv_id = turn1["conversation_id"]
        turn2 = assistant.handle_turn("Now show only those larger than 800 square meters", aoi_id="houston_tanks", conversation_id=conv_id)
        turn3 = assistant.handle_turn("Explain how you calculated this result", aoi_id="houston_tanks", conversation_id=conv_id)
        turn4 = assistant.handle_turn("Detect solar panels on houston_tanks", aoi_id="houston_tanks", conversation_id=conv_id)

        # Negative test: invalid Groq API key
        bad_client = LLMClient(api_key="invalid_key_123")
        bad_sql_err = None
        try:
            gen_bad = SQLGenerator(llm_client=bad_client)
            plan_tmp = QueryPlanner(llm_client=bad_client).plan("How many storage tanks in houston_tanks?", "houston_tanks")
            gen_bad.generate_and_execute(plan_tmp)
        except Exception as exc:
            bad_sql_err = f"{type(exc).__name__}: {str(exc)[:180]}"

        with eng.connect() as conn:
            exact_houston_tanks = int(conn.execute(text("SELECT COUNT(*) FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' AND LOWER(class_label) = 'storage tank';")).scalar() or 0)
            exact_gt800 = int(conn.execute(text("SELECT COUNT(*) FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' AND area_sqm > 800;")).scalar() or 0)

        out["terra_ai_llm"] = {
            "exact_db_tank_count": exact_houston_tanks,
            "turn1_summary": turn1["assistant_message"],
            "turn1_scalar": turn1["tool_result"]["data"].get("scalar_result"),
            "turn1_sql": turn1["tool_result"].get("sql"),
            "exact_db_gt800_count": exact_gt800,
            "turn2_summary": turn2["assistant_message"],
            "turn2_rows": turn2["tool_result"]["data"].get("row_count"),
            "turn2_sql": turn2["tool_result"].get("sql"),
            "turn3_explain_tool": turn3["tool_result"]["tool_name"],
            "turn3_explain_msg": turn3["assistant_message"],
            "turn4_gate_status": turn4["tool_result"]["status"],
            "invalid_api_key_behavior": bad_sql_err or "Did not raise",
        }

        # 4. Global AOI End-to-End Ingestion (Southern Hemisphere Santiago Chile)
        print("=== 4. Testing Global AOI Search + STAC + OSM End-to-End (Santiago Chile) ===")
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :a;"), {"a": global_aoi_id})
        geo_hits = geocode_query("Santiago, Chile", limit=3)
        santiago_utm = get_utm_epsg(-70.6693, -33.4489)  # Expect 32719
        s_bbox = [-70.672, -33.452, -70.666, -33.446]
        stac_hits = search_stac_scenes(bbox_4326=tuple(s_bbox), collections=["sentinel-2-l2a"], max_cloud_cover=35.0, limit=3)

        reg_s = create_aoi_record_pending(
            aoi_id=global_aoi_id, name="Santiago Center Global Test", bbox_4326=s_bbox,
            project_id="proj_terrasql_demo", source_type="stac_sentinel2",
        )
        sj = create_job("aoi_ingestion", aoi_id=global_aoi_id, project_id="proj_terrasql_demo", user_id=None, queue_name="cpu", params={})
        run_aoi_ingestion_job(
            job_id=sj["id"], aoi_id=global_aoi_id, bbox_4326=tuple(reg_s["bbox_4326"]),
            utm_epsg=int(reg_s["utm_epsg"]), imagery_source="stac_sentinel2",
            ingest_osm=True, project_id="proj_terrasql_demo",
        )
        with eng.connect() as conn:
            arow = conn.execute(text("SELECT status, utm_epsg, raster_path, imagery_id, gsd_meters FROM aois WHERE aoi_id = :a;"), {"a": global_aoi_id}).fetchone()
            osm_r = int(conn.execute(text("SELECT COUNT(*) FROM osm_roads WHERE aoi_id = :a;"), {"a": global_aoi_id}).scalar() or 0)
            osm_b = int(conn.execute(text("SELECT COUNT(*) FROM osm_buildings WHERE aoi_id = :a;"), {"a": global_aoi_id}).scalar() or 0)

        out["global_aoi_e2e"] = {
            "geocode_hits": len(geo_hits),
            "top_geocode": geo_hits[0] if geo_hits else None,
            "santiago_utm_epsg": santiago_utm,
            "stac_scenes_found": len(stac_hits),
            "ingested_aoi": {
                "status": arow.status if arow else None,
                "utm_epsg": arow.utm_epsg if arow else None,
                "has_raster_file": bool(arow and arow.raster_path and Path(arow.raster_path).exists()),
                "imagery_id": arow.imagery_id if arow else None,
                "gsd_meters": arow.gsd_meters if arow else None,
                "osm_roads": osm_r,
                "osm_buildings": osm_b,
            },
        }

    finally:
        with eng.begin() as conn:
            if conv_id:
                conn.execute(text("DELETE FROM messages WHERE conversation_id = :c;"), {"c": conv_id})
                conn.execute(text("DELETE FROM conversations WHERE id = :c;"), {"c": conv_id})
            if test_job_id:
                conn.execute(text("DELETE FROM jobs WHERE id = :j;"), {"j": test_job_id})
            r_glob = conn.execute(text("SELECT raster_path FROM aois WHERE aoi_id = :a;"), {"a": global_aoi_id}).fetchone()
            if r_glob and r_glob.raster_path:
                Path(r_glob.raster_path).unlink(missing_ok=True)
            conn.execute(text("DELETE FROM imagery_assets WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM osm_roads WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM osm_buildings WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM osm_waterways WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :a;"), {"a": global_aoi_id})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :a;"), {"a": global_aoi_id})

    p = Path("docs/audit/evidence/step5_jobs_celery_ai_audit.json")
    p.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print("Saved Step 5 evidence:", p)


if __name__ == "__main__":
    run_step5_audit()
