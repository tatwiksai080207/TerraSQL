from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import rasterio
import torch
from rasterio.warp import transform_bounds
from sqlalchemy import text

from db.connection import get_admin_engine
from src.config import settings
from src.ingestion.crs_utils import get_utm_epsg
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.topology.postgis_ingestor import PostGISTopologyIngestor
from src.topology.python_cleaner import PythonTopologyCleaner
from src.vision.cache_utils import (
    DEFAULT_MODEL_SIGNATURE,
    compute_extraction_cache_hash,
    normalize_class_label,
)
from src.workers.job_store import complete_job, fail_job, is_job_cancelled, update_job_progress
from src.workers.locks import acquire_gpu_lock

logger = logging.getLogger(__name__)


def run_detection_job(
    job_id: str,
    aoi_ids: List[str],
    target_labels: List[str],
    cleaning_mode: str = "python_morph",
    box_threshold: float = 0.12,
    text_threshold: float = 0.12,
    min_score: float = 0.22,
    global_nms_iou: float = 0.35,
    force_refresh: bool = False,
    custom_negatives: Optional[List[str]] = None,
    simplify_tol: float = 1.0,
    min_area_sqm: float = 15.0,
) -> None:
    """Execute sequential FP16 multi-class, multi-AOI vision detection under exclusive 4 GB GPU lock."""
    from src.vision.tiled_inference import TiledInferenceEngine

    eng = get_admin_engine()
    ingestor = PostGISTopologyIngestor(engine=eng)
    labels = [normalize_class_label(lbl) or lbl.strip().lower() for lbl in target_labels if lbl.strip()]
    if not labels or not aoi_ids:
        fail_job(job_id, "Detection job requires at least one AOI ID and one target label.")
        return

    update_job_progress(job_id, "initializing_models", 5.0, status="running")
    if is_job_cancelled(job_id):
        return

    cuda_available = torch.cuda.is_available()
    device_warning = (
        None
        if cuda_available
        else "CUDA GPU not available; running vision pipeline on CPU (reduced speed)."
    )

    total_tasks = len(aoi_ids) * len(labels)
    completed_tasks = 0
    results_summary: List[Dict[str, Any]] = []
    peak_vram_mb = 0.0

    try:
        # Fast pre-check before acquiring GPU lock or instantiating heavy model runners
        pending_work: List[tuple[str, str, Any, str, str, int, str]] = []
        for aoi_id in aoi_ids:
            with eng.connect() as conn:
                aoi_row = conn.execute(
                    text("SELECT aoi_id, raster_path, utm_epsg, project_id, imagery_id FROM aois WHERE aoi_id = :aoi;"),
                    {"aoi": aoi_id},
                ).fetchone()

            if not aoi_row or not aoi_row.raster_path or not Path(aoi_row.raster_path).exists():
                results_summary.append({
                    "aoi_id": aoi_id,
                    "status": "skipped",
                    "reason": "GeoTIFF raster missing for AOI.",
                })
                completed_tasks += len(labels)
                continue

            raster_path = Path(aoi_row.raster_path)
            utm_epsg = aoi_row.utm_epsg
            if not utm_epsg:
                with rasterio.open(raster_path) as src:
                    epsg = src.crs.to_epsg() if src.crs else None
                    if epsg and (32601 <= epsg <= 32660 or 32701 <= epsg <= 32760):
                        utm_epsg = int(epsg)
                    elif src.crs:
                        w, s, e, n = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
                        utm_epsg = get_utm_epsg((w + e) / 2.0, (s + n) / 2.0)

            imagery_id = aoi_row.imagery_id or ""
            project_id = aoi_row.project_id or "proj_terrasql_demo"
            neg_sig = ",".join(custom_negatives) if custom_negatives else "default"

            for class_label in labels:
                cache_hash = compute_extraction_cache_hash(
                    aoi_id=aoi_id,
                    class_label=class_label,
                    extraction_mode="terrasql_hybrid",
                    cleaning_mode=cleaning_mode,
                    imagery_id=imagery_id,
                    model_signature=DEFAULT_MODEL_SIGNATURE,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                    min_score=min_score,
                    negatives_signature=neg_sig,
                    simplify_tol=simplify_tol,
                    min_area_sqm=min_area_sqm,
                    global_nms_iou=global_nms_iou,
                )

                if not force_refresh:
                    with eng.connect() as conn:
                        cached = conn.execute(
                            text(
                                """
                                SELECT feature_count, engine_used
                                FROM extraction_cache_log
                                WHERE aoi_id = :aoi
                                  AND LOWER(class_label) = :lbl
                                  AND cleaning_mode = :cm
                                  AND cache_hash = :ch
                                LIMIT 1;
                                """
                            ),
                            {"aoi": aoi_id, "lbl": class_label, "cm": cleaning_mode, "ch": cache_hash},
                        ).fetchone()
                    if cached is not None:
                        completed_tasks += 1
                        pct = 15.0 + (completed_tasks / total_tasks) * 80.0
                        update_job_progress(job_id, f"cache_hit:{aoi_id}:{class_label}", pct)
                        results_summary.append({
                            "aoi_id": aoi_id,
                            "class_label": class_label,
                            "cache_hit": True,
                            "feature_count": int(cached.feature_count),
                            "engine_used": cached.engine_used,
                        })
                        continue

                pending_work.append((aoi_id, class_label, raster_path, imagery_id, project_id, int(utm_epsg), cache_hash))

        if pending_work:
            update_job_progress(job_id, "waiting_for_gpu_lock", 15.0, status="running")
            with acquire_gpu_lock(holder_id=f"job:{job_id}"):
                if is_job_cancelled(job_id):
                    return

                engine = TiledInferenceEngine(
                    gdino_model_id=settings.GDINO_MODEL_ID,
                    sam_model_id=settings.SAM_MODEL_ID,
                    remoteclip_variant=settings.REMOTECLIP_VARIANT,
                    checkpoint_dir=settings.CHECKPOINT_DIR,
                    device=settings.DEVICE,
                    use_fp16=settings.USE_FP16,
                    sam_chunk_size=settings.SAM_BOX_CHUNK_SIZE,
                    remoteclip_batch_size=settings.REMOTECLIP_BATCH_SIZE,
                )

                for aoi_id, class_label, raster_path, imagery_id, project_id, utm_epsg, cache_hash in pending_work:
                    if is_job_cancelled(job_id):
                        return

                    out_dir = Path(settings.OUTPUT_DIR) / aoi_id

                    pct_start = 15.0 + (completed_tasks / total_tasks) * 80.0
                    update_job_progress(job_id, f"detecting:{aoi_id}:{class_label}", pct_start)

                    if cuda_available:
                        torch.cuda.reset_peak_memory_stats()

                    res = engine.run_on_geotiff(
                        geotiff_path=raster_path,
                        target_label=class_label,
                        output_dir=out_dir,
                        box_threshold=box_threshold,
                        text_threshold=text_threshold,
                        min_final_score=min_score,
                        global_nms_iou=global_nms_iou,
                        negatives=custom_negatives,
                        aoi_id=aoi_id,
                    )
                    if cuda_available:
                        vram_mb = torch.cuda.max_memory_allocated() / (1024.0 * 1024.0)
                        peak_vram_mb = max(peak_vram_mb, round(vram_mb, 1))

                    # Topology vectorization & cleaning
                    mask_path = res["mask_path"]
                    t_clean = time.perf_counter()
                    engine_used = cleaning_mode
                    fallback_reason = None

                    if cleaning_mode == "grass":
                        cleaner = GrassTopologyCleaner()
                        gpkg_path = out_dir / f"{class_label.replace(' ', '_')}_cleaned.gpkg"
                        records = cleaner.clean_mask_geotiff(
                            mask_path,
                            gpkg_path,
                            utm_epsg=int(utm_epsg),
                            min_area=min_area_sqm,
                            simplify_tol=simplify_tol,
                        )
                        engine_used = cleaner.last_engine_used
                        fallback_reason = cleaner.last_fallback_reason
                    else:
                        with rasterio.open(mask_path) as src:
                            mask_data = src.read(1)
                            transform = src.transform
                        records = PythonTopologyCleaner.clean_mask(
                            mask_data,
                            transform,
                            mode="python_morph",
                            min_area_sqm=min_area_sqm,
                            simplify_tol=simplify_tol,
                        )
                        engine_used = "python_morph"

                    cleaning_sec = round(time.perf_counter() - t_clean, 3)

                    ing_res = ingestor.ingest_features(
                        aoi_id=aoi_id,
                        class_label=class_label,
                        extraction_mode="terrasql_hybrid",
                        cleaning_mode=cleaning_mode,
                        cleaned_records=records,
                        utm_epsg=int(utm_epsg),
                        confidence=res.get("mean_confidence", 0.85),
                        remoteclip_prob=res.get("mean_remoteclip_prob"),
                        gdino_score=res.get("mean_gdino_score"),
                        inference_sec=res.get("inference_sec", 0.0),
                        cleaning_sec=cleaning_sec,
                        detections_meta=res.get("detections"),
                        imagery_id=imagery_id,
                        job_id=job_id,
                        cache_hash=cache_hash,
                        engine_used=engine_used,
                        box_threshold=box_threshold,
                        text_threshold=text_threshold,
                        min_score=min_score,
                        project_id=project_id,
                    )

                    completed_tasks += 1
                    pct_done = 15.0 + (completed_tasks / total_tasks) * 80.0
                    update_job_progress(job_id, f"ingested:{aoi_id}:{class_label}", pct_done)

                    results_summary.append({
                        "aoi_id": aoi_id,
                        "class_label": class_label,
                        "cache_hit": False,
                        "feature_count": ing_res["inserted_count"],
                        "inference_sec": res.get("inference_sec", 0.0),
                        "cleaning_sec": cleaning_sec,
                        "engine_used": engine_used,
                        "fallback_reason": fallback_reason,
                    })

        complete_job(
            job_id,
            {
                "tasks": results_summary,
                "peak_vram_mb": peak_vram_mb,
                "device_warning": device_warning,
            },
        )
    except Exception as exc:
        logger.exception("Detection job %s failed: %s", job_id, exc)
        fail_job(job_id, str(exc))
        raise
