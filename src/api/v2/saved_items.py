from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from shapely.geometry import shape
from sqlalchemy import text

from db.connection import get_admin_engine
from src.auth.dependencies import (
    AuthenticatedUser,
    check_aoi_access,
    get_accessible_aoi_ids,
    get_current_user,
    get_optional_user,
)
from src.ingestion.validators import flatten_shapely_geometry

router = APIRouter(prefix="/api/v2", tags=["Saved Queries & Annotations"])


class SavedQueryCreateRequest(BaseModel):
    aoi_id: str
    project_id: Optional[str] = "proj_terrasql_demo"
    title: str = Field(..., min_length=1, max_length=120)
    prompt: str = Field(..., min_length=1, max_length=1000)
    generated_sql: str = ""


class AnnotationCreateRequest(BaseModel):
    aoi_id: str
    project_id: Optional[str] = "proj_terrasql_demo"
    title: str = Field(..., min_length=1, max_length=120)
    notes: str = Field(default="", max_length=1000)
    geometry: Dict[str, Any]


@router.get("/saved-queries")
def list_saved_queries(
    aoi_id: Optional[str] = Query(default=None),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    accessible = get_accessible_aoi_ids(user)
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text("SELECT id, project_id, aoi_id, user_id, title, prompt, generated_sql, created_at FROM saved_queries ORDER BY created_at DESC LIMIT 100;")
        ).fetchall()
    return {
        "saved_queries": [
            {
                "id": r.id,
                "project_id": r.project_id,
                "aoi_id": r.aoi_id,
                "title": r.title,
                "prompt": r.prompt,
                "generated_sql": r.generated_sql,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
            if (not aoi_id or r.aoi_id == aoi_id)
            and (not r.aoi_id or r.aoi_id in accessible)
            and (not r.user_id or (user and (r.user_id == user.id or user.role == "admin")))
        ]
    }


@router.post("/saved-queries", status_code=status.HTTP_201_CREATED)
def create_saved_query(
    payload: SavedQueryCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    check_aoi_access(payload.aoi_id, user, require_write=False)
    qid = f"sq_{uuid.uuid4().hex[:10]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO saved_queries (id, project_id, aoi_id, user_id, title, prompt, generated_sql)
                VALUES (:id, :pid, :aoi, :uid, :t, :p, :s);
                """
            ),
            {
                "id": qid,
                "pid": payload.project_id,
                "aoi": payload.aoi_id,
                "uid": user.id,
                "t": payload.title.strip(),
                "p": payload.prompt.strip(),
                "s": payload.generated_sql,
            },
        )
    return {"saved_query": {"id": qid, **payload.model_dump()}}


@router.delete("/saved-queries/{query_id}")
def delete_saved_query(
    query_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    eng = get_admin_engine()
    with eng.begin() as conn:
        row = conn.execute(text("SELECT user_id FROM saved_queries WHERE id = :id;"), {"id": query_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Saved query not found.")
        if row.user_id != user.id and user.role != "admin":
            raise HTTPException(status_code=403, detail="Cannot delete another user's saved query.")
        conn.execute(text("DELETE FROM saved_queries WHERE id = :id;"), {"id": query_id})
    return {"status": "deleted", "id": query_id}


@router.get("/annotations")
def list_annotations(
    aoi_id: str = Query(...),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    check_aoi_access(aoi_id, user, require_write=False)
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, project_id, aoi_id, user_id, title, notes, ST_AsGeoJSON(geom_4326) AS geojson, created_at
                FROM annotations WHERE aoi_id = :aoi ORDER BY created_at DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()
    return {
        "annotations": [
            {
                "id": r.id,
                "title": r.title,
                "notes": r.notes,
                "geometry": json.loads(r.geojson) if r.geojson else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
            if not r.user_id or (user and (r.user_id == user.id or user.role == "admin"))
        ]
    }


@router.post("/annotations", status_code=status.HTTP_201_CREATED)
def create_annotation(
    payload: AnnotationCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    check_aoi_access(payload.aoi_id, user, require_write=True)
    geom = flatten_shapely_geometry(shape(payload.geometry))
    if geom is None or geom.is_empty:
        raise HTTPException(status_code=400, detail="Annotation geometry is invalid or empty.")
    aid = f"ann_{uuid.uuid4().hex[:10]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO annotations (id, project_id, aoi_id, user_id, title, notes, geom_4326)
                VALUES (:id, :pid, :aoi, :uid, :t, :n, ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326));
                """
            ),
            {
                "id": aid,
                "pid": payload.project_id,
                "aoi": payload.aoi_id,
                "uid": user.id,
                "t": payload.title.strip(),
                "n": payload.notes.strip(),
                "wkt": geom.wkt,
            },
        )
    return {"annotation": {"id": aid, **payload.model_dump()}}


@router.delete("/annotations/{ann_id}")
def delete_annotation(
    ann_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    eng = get_admin_engine()
    with eng.begin() as conn:
        row = conn.execute(text("SELECT user_id FROM annotations WHERE id = :id;"), {"id": ann_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Annotation not found.")
        if row.user_id != user.id and user.role != "admin":
            raise HTTPException(status_code=403, detail="Cannot delete another user's annotation.")
        conn.execute(text("DELETE FROM annotations WHERE id = :id;"), {"id": ann_id})
    return {"status": "deleted", "id": ann_id}
