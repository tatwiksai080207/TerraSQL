from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import (
    AuthenticatedUser,
    check_aoi_access,
    get_accessible_aoi_ids,
    get_current_user,
    get_optional_user,
)

router = APIRouter(prefix="/api/v2/bookmarks", tags=["Map Bookmarks"])


class BookmarkCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    aoi_id: Optional[str] = None
    project_id: Optional[str] = "proj_terrasql_demo"
    lon: float = Field(..., ge=-180.0, le=180.0)
    lat: float = Field(..., ge=-90.0, le=90.0)
    height_m: float = Field(default=2500.0, ge=50.0, le=20000000.0)
    heading_deg: float = Field(default=0.0, ge=0.0, le=360.0)
    pitch_deg: float = Field(default=-45.0, ge=-90.0, le=90.0)
    roll_deg: float = Field(default=0.0, ge=-180.0, le=180.0)


@router.get("")
def list_bookmarks(
    aoi_id: Optional[str] = Query(default=None),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List saved camera bookmarks filtered to permitted AOIs/projects."""
    if aoi_id:
        check_aoi_access(aoi_id, user, require_write=False)

    accessible = get_accessible_aoi_ids(user)
    eng = get_admin_engine()
    with eng.connect() as conn:
        if aoi_id:
            rows = conn.execute(
                text(
                    """
                    SELECT id, project_id, aoi_id, user_id, name, lon, lat, height_m,
                           heading_deg, pitch_deg, roll_deg, created_at
                    FROM bookmarks
                    WHERE aoi_id = :aoi
                    ORDER BY created_at DESC;
                    """
                ),
                {"aoi": aoi_id},
            ).fetchall()
        else:
            rows = conn.execute(
                text(
                    """
                    SELECT id, project_id, aoi_id, user_id, name, lon, lat, height_m,
                           heading_deg, pitch_deg, roll_deg, created_at
                    FROM bookmarks
                    ORDER BY created_at DESC;
                    """
                )
            ).fetchall()

    items = []
    for r in rows:
        if r.aoi_id and r.aoi_id not in accessible:
            continue
        if r.user_id and (not user or (r.user_id != user.id and user.role != "admin")):
            continue
        items.append(
            {
                "id": r.id,
                "project_id": r.project_id,
                "aoi_id": r.aoi_id,
                "name": r.name,
                "lon": float(r.lon),
                "lat": float(r.lat),
                "height_m": float(r.height_m),
                "heading_deg": float(r.heading_deg),
                "pitch_deg": float(r.pitch_deg),
                "roll_deg": float(r.roll_deg),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {"bookmarks": items}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_bookmark(
    payload: BookmarkCreateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Save a 3D globe camera bookmark cleanly to PostgreSQL (requires authentication)."""
    if payload.aoi_id:
        check_aoi_access(payload.aoi_id, user, require_write=False)

    bm_id = f"bm_{uuid.uuid4().hex[:10]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO bookmarks (id, project_id, aoi_id, user_id, name, lon, lat, height_m, heading_deg, pitch_deg, roll_deg)
                VALUES (:id, :pid, :aoi, :uid, :name, :lon, :lat, :h, :hdg, :pitch, :roll);
                """
            ),
            {
                "id": bm_id,
                "pid": payload.project_id,
                "aoi": payload.aoi_id,
                "uid": user.id if user else None,
                "name": payload.name.strip(),
                "lon": payload.lon,
                "lat": payload.lat,
                "h": payload.height_m,
                "hdg": payload.heading_deg,
                "pitch": payload.pitch_deg,
                "roll": payload.roll_deg,
            },
        )
    record_audit_log(action="bookmark.create", user_id=user.id if user else None, aoi_id=payload.aoi_id, detail=payload.name, request=request)
    return {
        "bookmark": {
            "id": bm_id,
            **payload.model_dump(),
        }
    }


@router.delete("/{bookmark_id}")
def delete_bookmark(
    bookmark_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Delete a saved camera bookmark owned by the current user or admin."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        row = conn.execute(text("SELECT user_id, aoi_id FROM bookmarks WHERE id = :id;"), {"id": bookmark_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Bookmark not found.")
        if row.user_id != user.id and user.role != "admin":
            raise HTTPException(status_code=403, detail="Cannot delete another user's bookmark.")
        conn.execute(text("DELETE FROM bookmarks WHERE id = :id;"), {"id": bookmark_id})
    return {"status": "deleted", "id": bookmark_id}
