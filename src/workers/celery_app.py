from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional

from celery import Celery

from src.config import settings
from src.workers.job_store import create_job, fail_job, is_job_cancelled

logger = logging.getLogger(__name__)

celery_app = Celery(
    "terrasql",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["src.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_routes={
        "src.workers.tasks.run_aoi_ingestion_task": {"queue": "cpu"},
        "src.workers.tasks.run_spatial_analysis_task": {"queue": "cpu"},
        "src.workers.tasks.run_vlm_detection_task": {"queue": "gpu"},
    },
)

# Bounded local thread pools for WORKER_MODE=embedded (safe single-GPU concurrency on Windows)
_CPU_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="terrasql-cpu")
_GPU_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="terrasql-gpu")


def dispatch_background_job(
    job_type: str,
    aoi_id: str,
    project_id: Optional[str],
    user_id: Optional[str],
    queue_name: str,
    params: Dict[str, Any],
    embedded_fn: Callable[[str], Any],
    celery_task_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a durable DB job and dispatch via Celery or embedded Windows worker pool."""
    job = create_job(
        job_type=job_type,
        aoi_id=aoi_id,
        project_id=project_id,
        user_id=user_id,
        queue_name=queue_name,
        params=params,
    )
    job_id = job["id"]

    if settings.WORKER_MODE.strip().lower() == "celery" and celery_task_name:
        try:
            async_res = celery_app.send_task(
                celery_task_name,
                args=[job_id],
                queue=queue_name,
            )
            return {**job, "celery_task_id": async_res.id}
        except Exception as exc:
            logger.warning("Celery broker unavailable (%s); falling back to embedded executor.", exc)

    executor = _GPU_EXECUTOR if queue_name == "gpu" else _CPU_EXECUTOR

    def _safe_runner() -> None:
        try:
            if is_job_cancelled(job_id):
                return
            embedded_fn(job_id)
        except Exception as exc:
            logger.exception("Background job %s (%s) failed: %s", job_id, job_type, exc)
            fail_job(job_id, str(exc))

    executor.submit(_safe_runner)
    return job
