from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from src.auth.dependencies import (
    AuthenticatedUser,
    check_aoi_access,
    get_accessible_aoi_ids,
    get_optional_user,
)
from src.workers.celery_app import dispatch_background_job
from src.workers.job_store import get_job, list_jobs, request_cancel_job
from src.workers.tasks import run_aoi_ingestion_task, run_vlm_detection_task

router = APIRouter(prefix="/api/v2/jobs", tags=["Background Jobs & Events"])


def _get_accessible_job(
    job_id: str, user: Optional[AuthenticatedUser], require_write: bool = False
) -> Dict[str, Any]:
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    aoi_ids = set(job["params"].get("aoi_ids") or [])
    if job["aoi_id"]:
        aoi_ids.add(job["aoi_id"])
    for aoi_id in aoi_ids:
        check_aoi_access(aoi_id, user, require_write=require_write)
    if not aoi_ids and (not user or (user.id != job["user_id"] and user.role != "admin")):
        raise HTTPException(status_code=403, detail="Access denied to this job.")
    return job


@router.get("")
def list_background_jobs(
    aoi_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List durable background processing jobs scoped to accessible AOIs."""
    if aoi_id:
        check_aoi_access(aoi_id, user, require_write=False)
    allowed_aois = get_accessible_aoi_ids(user)
    rows = list_jobs(
        aoi_id=aoi_id, status_filter=status, limit=limit,
        allowed_aoi_ids=sorted(allowed_aois), user_id=user.id if user else None,
    )
    return {"jobs": rows}


@router.get("/{job_id}")
def get_job_status(
    job_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Get detailed live status, stage, timestamps, and result payload for a job."""
    return {"job": _get_accessible_job(job_id, user)}


@router.get("/{job_id}/stream")
async def stream_job_events(
    job_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> StreamingResponse:
    """Server-Sent Events stream pushing real-time job progress until terminal completion."""
    await asyncio.to_thread(_get_accessible_job, job_id, user)

    async def event_generator() -> AsyncIterator[str]:
        last_sig = ""
        for _ in range(360):
            current = await asyncio.to_thread(get_job, job_id)
            if not current:
                break
            sig = f"{current['status']}:{current['stage']}:{current['progress_pct']}"
            if sig != last_sig:
                yield f"data: {json.dumps(current)}\n\n"
                last_sig = sig
            if current["status"] in ("completed", "failed", "cancelled"):
                break
            await asyncio.sleep(0.6)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/{job_id}/cancel")
def cancel_background_job(
    job_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Cancel a queued or active background job."""
    _get_accessible_job(job_id, user, require_write=True)
    updated = request_cancel_job(job_id)
    return {"job": updated}


@router.post("/{job_id}/retry")
def retry_background_job(
    job_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Retry a failed or cancelled ingestion/detection job."""
    job = _get_accessible_job(job_id, user, require_write=True)
    if job["status"] not in ("failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Only failed or cancelled jobs can be retried.")
    task = {
        "aoi_ingestion": run_aoi_ingestion_task,
        "vlm_detection": run_vlm_detection_task,
        "vlm_batch_detection": run_vlm_detection_task,
    }.get(job["job_type"])
    if not task:
        raise HTTPException(status_code=400, detail="This job type does not support retry.")

    return {"job": dispatch_background_job(
        job_type=job["job_type"],
        aoi_id=job["aoi_id"],
        project_id=job["project_id"],
        user_id=user.id if user else None,
        queue_name=job["queue_name"],
        params=job["params"],
        embedded_fn=task.run,
        celery_task_name=task.name,
    )}
