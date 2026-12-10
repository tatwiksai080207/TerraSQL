from __future__ import annotations

from src.ingestion.aoi_service import run_aoi_ingestion_job
from src.vision.detection_service import run_detection_job
from src.workers.celery_app import celery_app
from src.workers.job_store import fail_job, get_job


@celery_app.task(name="src.workers.tasks.run_aoi_ingestion_task")
def run_aoi_ingestion_task(job_id: str) -> None:
    """Celery task executing global AOI OSM and STAC ingestion."""
    job = get_job(job_id)
    if not job:
        return
    params = job.get("params") or {}
    bbox = params["bbox_4326"]
    try:
        run_aoi_ingestion_job(
            job_id=job_id,
            aoi_id=job["aoi_id"],
            bbox_4326=(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])),
            utm_epsg=int(params["utm_epsg"]),
            imagery_source=params.get("imagery_source", "stac_auto"),
            stac_collection=params.get("stac_collection"),
            stac_item_id=params.get("stac_item_id"),
            max_cloud_cover=float(params.get("max_cloud_cover", 35.0)),
            ingest_osm=bool(params.get("ingest_osm", True)),
            project_id=job.get("project_id"),
        )
    except Exception as exc:
        fail_job(job_id, str(exc))
        raise


@celery_app.task(name="src.workers.tasks.run_vlm_detection_task")
def run_vlm_detection_task(job_id: str) -> None:
    """Celery GPU worker task running sequential FP16 object detection and topology cleaning."""
    job = get_job(job_id)
    if not job:
        return
    params = job.get("params") or {}
    try:
        run_detection_job(
            job_id=job_id,
            aoi_ids=list(params.get("aoi_ids") or [job["aoi_id"]]),
            target_labels=list(params.get("target_labels") or []),
            cleaning_mode=params.get("cleaning_mode", "python_morph"),
            box_threshold=float(params.get("box_threshold", 0.12)),
            text_threshold=float(params.get("text_threshold", 0.12)),
            min_score=float(params.get("min_score", 0.22)),
            global_nms_iou=float(params.get("global_nms_iou", 0.35)),
            force_refresh=bool(params.get("force_refresh", False)),
            custom_negatives=params.get("custom_negatives"),
            simplify_tol=float(params.get("simplify_tol", 1.0)),
            min_area_sqm=float(params.get("min_area_sqm", 15.0)),
        )
    except Exception as exc:
        fail_job(job_id, str(exc))
        raise
