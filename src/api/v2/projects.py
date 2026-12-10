from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import (
    AuthenticatedUser,
    get_current_user,
    get_optional_user,
    require_project_access,
)
from src.config import settings

router = APIRouter(prefix="/api/v2/projects", tags=["Projects & Workspaces"])


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    default_aoi_id: Optional[str] = None
    workspace_state: Dict[str, Any] = Field(default_factory=dict)


class UpdateProjectRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    default_aoi_id: Optional[str] = None
    workspace_state: Optional[Dict[str, Any]] = None


class ShareProjectRequest(BaseModel):
    identifier: str = Field(..., description="Collaborator username or email")
    permission: str = Field(default="viewer", pattern="^(viewer|editor)$")


@router.get("")
def list_projects(user: Optional[AuthenticatedUser] = Depends(get_optional_user)) -> Dict[str, Any]:
    """List workspace projects accessible to the current user (or public demo when unauthenticated)."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        if user and user.role == "admin":
            rows = conn.execute(
                text(
                    """
                    SELECT p.id, p.name, p.description, p.owner_id, p.is_public_demo,
                           p.default_aoi_id, p.workspace_state, p.created_at, p.updated_at,
                           'owner' AS effective_permission,
                           (SELECT count(*) FROM aois a WHERE a.project_id = p.id) AS aoi_count
                    FROM projects p
                    ORDER BY p.is_public_demo DESC, p.updated_at DESC;
                    """
                )
            ).fetchall()
        elif user:
            rows = conn.execute(
                text(
                    """
                    SELECT DISTINCT p.id, p.name, p.description, p.owner_id, p.is_public_demo,
                           p.default_aoi_id, p.workspace_state, p.created_at, p.updated_at,
                           CASE
                             WHEN p.owner_id = :uid THEN 'owner'
                             WHEN pm.permission IS NOT NULL THEN pm.permission
                             ELSE 'viewer'
                           END AS effective_permission,
                           (SELECT count(*) FROM aois a WHERE a.project_id = p.id) AS aoi_count
                    FROM projects p
                    LEFT JOIN project_members pm ON p.id = pm.project_id AND pm.user_id = :uid
                    WHERE p.owner_id = :uid
                       OR pm.user_id = :uid
                       OR (p.is_public_demo = TRUE AND :allow_public = TRUE)
                    ORDER BY p.is_public_demo DESC, p.updated_at DESC;
                    """
                ),
                {"uid": user.id, "allow_public": settings.ALLOW_PUBLIC_DEMO_READS},
            ).fetchall()
        elif settings.ALLOW_PUBLIC_DEMO_READS:
            rows = conn.execute(
                text(
                    """
                    SELECT p.id, p.name, p.description, p.owner_id, p.is_public_demo,
                           p.default_aoi_id, p.workspace_state, p.created_at, p.updated_at,
                           'viewer' AS effective_permission,
                           (SELECT count(*) FROM aois a WHERE a.project_id = p.id) AS aoi_count
                    FROM projects p
                    WHERE p.is_public_demo = TRUE
                    ORDER BY p.updated_at DESC;
                    """
                )
            ).fetchall()
        else:
            rows = []

    return {
        "projects": [
            {
                "id": r.id,
                "name": r.name,
                "description": r.description or "",
                "owner_id": r.owner_id,
                "is_public_demo": bool(r.is_public_demo),
                "default_aoi_id": r.default_aoi_id,
                "workspace_state": r.workspace_state or {},
                "permission": r.effective_permission,
                "aoi_count": int(r.aoi_count or 0),
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: CreateProjectRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Create a new GIS project owned by the authenticated user."""
    proj_id = f"proj_{uuid.uuid4().hex[:10]}"
    engine = get_admin_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO projects (id, name, description, owner_id, is_public_demo, default_aoi_id, workspace_state)
                VALUES (:id, :name, :desc, :uid, FALSE, :default_aoi, CAST(:ws AS jsonb));
                """
            ),
            {
                "id": proj_id,
                "name": payload.name.strip(),
                "desc": payload.description.strip(),
                "uid": user.id,
                "default_aoi": payload.default_aoi_id,
                "ws": json.dumps(payload.workspace_state),
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO project_members (project_id, user_id, permission)
                VALUES (:pid, :uid, 'owner')
                ON CONFLICT (project_id, user_id) DO NOTHING;
                """
            ),
            {"pid": proj_id, "uid": user.id},
        )

    record_audit_log(action="project.create", user_id=user.id, project_id=proj_id, detail=payload.name, request=request)
    return {
        "project": {
            "id": proj_id,
            "name": payload.name.strip(),
            "description": payload.description.strip(),
            "owner_id": user.id,
            "is_public_demo": False,
            "default_aoi_id": payload.default_aoi_id,
            "workspace_state": payload.workspace_state,
            "permission": "owner",
        }
    }


@router.get("/{project_id}")
def get_project(
    project_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Fetch full project workspace details, AOIs, and collaborator permissions."""
    perm = require_project_access(project_id, user, min_permission="viewer")
    engine = get_admin_engine()
    with engine.connect() as conn:
        proj = conn.execute(
            text(
                """
                SELECT id, name, description, owner_id, is_public_demo, default_aoi_id,
                       workspace_state, created_at, updated_at
                FROM projects WHERE id = :pid;
                """
            ),
            {"pid": project_id},
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")

        aoi_rows = conn.execute(
            text(
                """
                SELECT aoi_id, name, source_type, gsd_meters, utm_epsg, status
                FROM aois WHERE project_id = :pid ORDER BY created_at DESC;
                """
            ),
            {"pid": project_id},
        ).fetchall()

        members = conn.execute(
            text(
                """
                SELECT u.id, u.username, u.email, u.full_name, pm.permission
                FROM project_members pm
                JOIN users u ON pm.user_id = u.id
                WHERE pm.project_id = :pid
                ORDER BY pm.created_at ASC;
                """
            ),
            {"pid": project_id},
        ).fetchall()

    return {
        "project": {
            "id": proj.id,
            "name": proj.name,
            "description": proj.description or "",
            "owner_id": proj.owner_id,
            "is_public_demo": bool(proj.is_public_demo),
            "default_aoi_id": proj.default_aoi_id,
            "workspace_state": proj.workspace_state or {},
            "permission": perm,
            "created_at": proj.created_at.isoformat() if proj.created_at else None,
            "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
        },
        "aois": [
            {
                "aoi_id": a.aoi_id,
                "name": a.name,
                "source_type": a.source_type,
                "gsd_meters": a.gsd_meters,
                "utm_epsg": a.utm_epsg,
                "status": a.status,
            }
            for a in aoi_rows
        ],
        "members": [
            {
                "user_id": m.id,
                "username": m.username,
                "email": (
                    m.email
                    if (perm == "owner" or (user and (m.id == user.id or user.role == "admin")))
                    else ""
                ),
                "full_name": m.full_name or "",
                "permission": m.permission,
            }
            for m in members
        ],
    }


@router.patch("/{project_id}")
def update_project(
    project_id: str,
    payload: UpdateProjectRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Update project metadata or persist workspace camera/layer state."""
    perm = require_project_access(project_id, user, min_permission="editor")
    engine = get_admin_engine()
    with engine.begin() as conn:
        if payload.name is not None:
            conn.execute(text("UPDATE projects SET name = :n, updated_at = NOW() WHERE id = :pid;"), {"n": payload.name.strip(), "pid": project_id})
        if payload.description is not None:
            conn.execute(text("UPDATE projects SET description = :d, updated_at = NOW() WHERE id = :pid;"), {"d": payload.description.strip(), "pid": project_id})
        if payload.default_aoi_id is not None:
            conn.execute(text("UPDATE projects SET default_aoi_id = :a, updated_at = NOW() WHERE id = :pid;"), {"a": payload.default_aoi_id, "pid": project_id})
        if payload.workspace_state is not None:
            conn.execute(text("UPDATE projects SET workspace_state = CAST(:ws AS jsonb), updated_at = NOW() WHERE id = :pid;"), {"ws": json.dumps(payload.workspace_state), "pid": project_id})

        proj = conn.execute(
            text("SELECT id, name, description, owner_id, is_public_demo, default_aoi_id, workspace_state, updated_at FROM projects WHERE id = :pid;"),
            {"pid": project_id},
        ).fetchone()

    record_audit_log(action="project.update", user_id=user.id, project_id=project_id, request=request)
    return {
        "project": {
            "id": proj.id,
            "name": proj.name,
            "description": proj.description or "",
            "owner_id": proj.owner_id,
            "is_public_demo": bool(proj.is_public_demo),
            "default_aoi_id": proj.default_aoi_id,
            "workspace_state": proj.workspace_state or {},
            "permission": perm,
            "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
        }
    }


@router.delete("/{project_id}")
def delete_project(
    project_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Delete a user-owned project (protects public research workspace from deletion)."""
    if project_id == "proj_terrasql_demo":
        raise HTTPException(status_code=403, detail="Cannot delete the built-in TerraSQL research demo workspace.")
    require_project_access(project_id, user, min_permission="owner")
    engine = get_admin_engine()
    with engine.begin() as conn:
        aoi_rows = conn.execute(text("SELECT aoi_id FROM aois WHERE project_id = :pid;"), {"pid": project_id}).fetchall()
        conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": project_id})
    import shutil
    from pathlib import Path
    from src.config import settings
    for r in aoi_rows:
        shutil.rmtree(Path(settings.DATA_DIR) / "aois" / str(r.aoi_id), ignore_errors=True)
        shutil.rmtree(Path(settings.DATA_DIR) / "uploads" / str(r.aoi_id), ignore_errors=True)
    record_audit_log(action="project.delete", user_id=user.id, project_id=project_id, request=request)
    return {"status": "deleted", "project_id": project_id}


@router.post("/{project_id}/members")
def share_project(
    project_id: str,
    payload: ShareProjectRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Share project access with another registered user (viewer or editor)."""
    require_project_access(project_id, user, min_permission="owner")
    ident = payload.identifier.strip().lower()
    engine = get_admin_engine()
    with engine.begin() as conn:
        target = conn.execute(
            text("SELECT id, username FROM users WHERE LOWER(username) = :i LIMIT 1;"),
            {"i": ident},
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Target collaborator account not found or ineligible.")

        conn.execute(
            text(
                """
                INSERT INTO project_members (project_id, user_id, permission)
                VALUES (:pid, :uid, :perm)
                ON CONFLICT (project_id, user_id) DO UPDATE SET permission = EXCLUDED.permission;
                """
            ),
            {"pid": project_id, "uid": target.id, "perm": payload.permission},
        )

    record_audit_log(
        action="project.share",
        user_id=user.id,
        project_id=project_id,
        detail=f"Shared with {target.username} as {payload.permission}",
        request=request,
    )
    return {
        "status": "shared",
        "project_id": project_id,
        "member": {
            "user_id": target.id,
            "username": target.username,
            "permission": payload.permission,
        },
    }


@router.get("/{project_id}/activity")
def get_project_activity(
    project_id: str,
    limit: int = 50,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Fetch audit activity timeline for an accessible project."""
    require_project_access(project_id, user, min_permission="viewer")
    capped_limit = max(1, min(limit, 200))
    engine = get_admin_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, user_id, aoi_id, action, status, detail, created_at
                FROM audit_logs
                WHERE project_id = :pid
                ORDER BY created_at DESC
                LIMIT :lim;
                """
            ),
            {"pid": project_id, "lim": capped_limit},
        ).fetchall()
    return {
        "project_id": project_id,
        "activity": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "aoi_id": r.aoi_id,
                "action": r.action,
                "status": r.status,
                "detail": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }
