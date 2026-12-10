from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_current_user, get_optional_user
from src.vision.cache_utils import normalize_class_label
from src.vision.detection_service import run_detection_job
from src.workers.celery_app import dispatch_background_job

router = APIRouter(prefix="/api/v2/detection", tags=["Vision AI Detection"])


class DetectionRunRequest(BaseModel):
    aoi_id: str
    target_labels: List[str] = Field(..., min_length=1, max_length=10)
    cleaning_mode: str = Field(default="python_morph", pattern="^(python_morph|grass)$")
    box_threshold: float = Field(default=0.12, ge=0.05, le=0.9)
    text_threshold: float = Field(default=0.12, ge=0.05, le=0.9)
    min_score: float = Field(default=0.22, ge=0.05, le=0.95)
    global_nms_iou: float = Field(default=0.35, ge=0.1, le=0.9)
    min_area_sqm: float = Field(default=15.0, ge=1.0, le=5000.0)
    simplify_tol: float = Field(default=1.0, ge=0.0, le=20.0)
    force_refresh: bool = False
    custom_negatives: Optional[List[str]] = None


class BatchDetectionRequest(BaseModel):
    aoi_ids: List[str] = Field(..., min_length=1, max_length=10)
    target_labels: List[str] = Field(..., min_length=1, max_length=10)
    cleaning_mode: str = Field(default="python_morph", pattern="^(python_morph|grass)$")
    box_threshold: float = Field(default=0.12, ge=0.05, le=0.9)
    text_threshold: float = Field(default=0.12, ge=0.05, le=0.9)
    min_score: float = Field(default=0.22, ge=0.05, le=0.95)
    force_refresh: bool = False


@router.post("/run", status_code=status.HTTP_202_ACCEPTED)
def dispatch_detection(
    payload: DetectionRunRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Queue asynchronous single or multi class object detection + topology cleaning job."""
    check_aoi_access(payload.aoi_id, user, require_write=True)
    params = payload.model_dump()
    params["aoi_ids"] = [payload.aoi_id]

    job = dispatch_background_job(
        job_type="vlm_detection",
        aoi_id=payload.aoi_id,
        project_id="proj_terrasql_demo",
        user_id=user.id if user else None,
        queue_name="gpu",
        params=params,
        celery_task_name="src.workers.tasks.run_vlm_detection_task",
        embedded_fn=lambda jid: run_detection_job(
            job_id=jid,
            aoi_ids=[payload.aoi_id],
            target_labels=payload.target_labels,
            cleaning_mode=payload.cleaning_mode,
            box_threshold=payload.box_threshold,
            text_threshold=payload.text_threshold,
            min_score=payload.min_score,
            global_nms_iou=payload.global_nms_iou,
            force_refresh=payload.force_refresh,
            custom_negatives=payload.custom_negatives,
            simplify_tol=payload.simplify_tol,
            min_area_sqm=payload.min_area_sqm,
        ),
    )
    record_audit_log(
        action="detection.dispatch",
        user_id=user.id if user else None,
        aoi_id=payload.aoi_id,
        detail=f"labels={payload.target_labels}, cleaner={payload.cleaning_mode}",
        request=request,
    )
    return {"job": job}


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED)
def dispatch_batch_detection(
    payload: BatchDetectionRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Queue a batch detection job sequentially across multiple AOIs safely sharing 1 GPU lock."""
    for aoi in payload.aoi_ids:
        check_aoi_access(aoi, user, require_write=True)

    params = payload.model_dump()
    job = dispatch_background_job(
        job_type="vlm_batch_detection",
        aoi_id=payload.aoi_ids[0],
        project_id="proj_terrasql_demo",
        user_id=user.id,
        queue_name="gpu",
        params=params,
        celery_task_name="src.workers.tasks.run_vlm_detection_task",
        embedded_fn=lambda jid: run_detection_job(
            job_id=jid,
            aoi_ids=payload.aoi_ids,
            target_labels=payload.target_labels,
            cleaning_mode=payload.cleaning_mode,
            box_threshold=payload.box_threshold,
            text_threshold=payload.text_threshold,
            min_score=payload.min_score,
            force_refresh=payload.force_refresh,
        ),
    )
    record_audit_log(
        action="detection.batch",
        user_id=user.id,
        aoi_id=payload.aoi_ids[0],
        detail=f"aois={payload.aoi_ids}, labels={payload.target_labels}",
        request=request,
    )
    return {"job": job}


@router.get("/cache/{aoi_id}")
def get_aoi_detection_cache(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Inspect extraction cache records (including zero detection caches and engine tags)."""
    check_aoi_access(aoi_id, user, require_write=False)
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT cache_id, class_label, extraction_mode, cleaning_mode, engine_used,
                       feature_count, inference_sec, cleaning_sec, imagery_id,
                       box_threshold, text_threshold, min_score, cache_hash, updated_at
                FROM extraction_cache_log
                WHERE aoi_id = :aoi
                ORDER BY updated_at DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()
    return {
        "aoi_id": aoi_id,
        "entries": [
            {
                "cache_id": r.cache_id,
                "class_label": r.class_label,
                "extraction_mode": r.extraction_mode,
                "cleaning_mode": r.cleaning_mode,
                "engine_used": r.engine_used,
                "feature_count": r.feature_count,
                "inference_sec": r.inference_sec,
                "cleaning_sec": r.cleaning_sec,
                "imagery_id": r.imagery_id,
                "box_threshold": r.box_threshold,
                "text_threshold": r.text_threshold,
                "min_score": r.min_score,
                "cache_hash": r.cache_hash,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ],
    }


@router.delete("/cache/{aoi_id}")
def invalidate_detection_cache(
    aoi_id: str,
    request: Request,
    class_label: Optional[str] = None,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Invalidate cached detection log entries and optionally clear stale features for re-extraction."""
    check_aoi_access(aoi_id, user, require_write=True)
    eng = get_admin_engine()
    with eng.begin() as conn:
        if class_label:
            norm = normalize_class_label(class_label) or class_label.strip().lower()
            res = conn.execute(
                text("DELETE FROM extraction_cache_log WHERE aoi_id = :aoi AND LOWER(class_label) = :lbl;"),
                {"aoi": aoi_id, "lbl": norm},
            )
        else:
            res = conn.execute(
                text("DELETE FROM extraction_cache_log WHERE aoi_id = :aoi;"),
                {"aoi": aoi_id},
            )
    record_audit_log(
        action="detection.cache_invalidate",
        user_id=user.id,
        aoi_id=aoi_id,
        detail=class_label or "ALL",
        request=request,
    )
    return {"status": "invalidated", "aoi_id": aoi_id, "removed_entries": res.rowcount}
