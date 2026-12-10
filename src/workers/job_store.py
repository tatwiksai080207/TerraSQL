from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from db.connection import get_admin_engine


def create_job(
    job_type: str,
    aoi_id: Optional[str] = None,
    project_id: Optional[str] = None,
    user_id: Optional[str] = None,
    queue_name: str = "cpu",
    params: Optional[Dict[str, Any]] = None,
    celery_task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a persistent background job record cleanly in PostgreSQL."""
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO jobs (id, project_id, aoi_id, user_id, job_type, queue_name,
                                  celery_task_id, status, stage, progress_pct, params_json)
                VALUES (:id, :pid, :aoi, :uid, :jtype, :qname, :ctid,
                        'queued', 'queued', 0.0, CAST(:params AS jsonb));
                """
            ),
            {
                "id": job_id,
                "pid": project_id,
                "aoi": aoi_id,
                "uid": user_id,
                "jtype": job_type,
                "qname": queue_name,
                "ctid": celery_task_id,
                "params": json.dumps(params or {}),
            },
        )
    return get_job(job_id) or {"id": job_id, "status": "queued"}


def update_job_progress(
    job_id: str,
    stage: str,
    progress_pct: float,
    status: str = "running",
    celery_task_id: Optional[str] = None,
) -> None:
    """Update real measurable stage progress on a running job without overwriting cancelled status."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE jobs
                SET status = :status,
                    stage = :stage,
                    progress_pct = :pct,
                    celery_task_id = COALESCE(:ctid, celery_task_id),
                    started_at = COALESCE(started_at, NOW())
                WHERE id = :id AND status IN ('queued', 'running');
                """
            ),
            {
                "id": job_id,
                "status": status,
                "stage": stage,
                "pct": max(0.0, min(100.0, float(progress_pct))),
                "ctid": celery_task_id,
            },
        )


def complete_job(job_id: str, result: Dict[str, Any], stage: str = "completed") -> None:
    """Mark job completed and persist JSON outputs."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE jobs
                SET status = 'completed',
                    stage = :stage,
                    progress_pct = 100.0,
                    result_json = CAST(:res AS jsonb),
                    completed_at = NOW()
                WHERE id = :id AND status IN ('queued', 'running');
                """
            ),
            {"id": job_id, "stage": stage, "res": json.dumps(result)},
        )


def fail_job(job_id: str, error_message: str, stage: str = "failed") -> None:
    """Mark job failed with explicit error details."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE jobs
                SET status = 'failed',
                    stage = :stage,
                    error_message = :err,
                    completed_at = NOW()
                WHERE id = :id AND status IN ('queued', 'running');
                """
            ),
            {"id": job_id, "stage": stage, "err": str(error_message)[:2000]},
        )


def request_cancel_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Request cancellation of a queued or running job."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE jobs
                SET status = 'cancelled',
                    stage = 'cancelled',
                    completed_at = NOW()
                WHERE id = :id AND status IN ('queued', 'running');
                """
            ),
            {"id": job_id},
        )
    return get_job(job_id)


def is_job_cancelled(job_id: str) -> bool:
    """Check whether a job has been cancelled before executing next stage."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        st = conn.execute(text("SELECT status FROM jobs WHERE id = :id;"), {"id": job_id}).scalar()
    return st == "cancelled"


def _row_to_dict(r: Any) -> Dict[str, Any]:
    return {
        "id": r.id,
        "project_id": r.project_id,
        "aoi_id": r.aoi_id,
        "user_id": r.user_id,
        "job_type": r.job_type,
        "queue_name": r.queue_name,
        "celery_task_id": r.celery_task_id,
        "status": r.status,
        "stage": r.stage,
        "progress_pct": float(r.progress_pct or 0.0),
        "params": r.params_json or {},
        "result": r.result_json or {},
        "error_message": r.error_message,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    eng = get_admin_engine()
    with eng.connect() as conn:
        r = conn.execute(text("SELECT * FROM jobs WHERE id = :id;"), {"id": job_id}).fetchone()
    return _row_to_dict(r) if r else None


def list_jobs(
    aoi_id: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 50,
    allowed_aoi_ids: Optional[list[str]] = None,
    user_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    eng = get_admin_engine()
    clauses = []
    params: Dict[str, Any] = {"lim": max(1, min(limit, 200))}
    if aoi_id:
        clauses.append("aoi_id = :aoi")
        params["aoi"] = aoi_id
    if status_filter:
        clauses.append("status = :st")
        params["st"] = status_filter
    if allowed_aoi_ids is not None:
        clauses.append(
            """((aoi_id = ANY(:allowed_aois)
                 AND COALESCE(params_json->'aoi_ids', '[]'::jsonb) <@ CAST(:allowed_json AS jsonb))
                OR (aoi_id IS NULL AND user_id = :uid))"""
        )
        params.update(
            allowed_aois=allowed_aoi_ids,
            allowed_json=json.dumps(allowed_aoi_ids),
            uid=user_id,
        )
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with eng.connect() as conn:
        rows = conn.execute(
            text(f"SELECT * FROM jobs {where_sql} ORDER BY created_at DESC LIMIT :lim;"),
            params,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]
