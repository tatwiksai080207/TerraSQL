from __future__ import annotations
from typing import List, Optional, Set
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import text

from db.connection import get_admin_engine
from src.auth.security import decode_access_token
from src.config import settings


_bearer_scheme = HTTPBearer(auto_error=False)

ROLE_RANK = {
    "viewer": 1,
    "editor": 2,
    "owner": 3,
}


class AuthenticatedUser(BaseModel):
    id: str
    email: str
    username: str
    full_name: str = ""
    role: str = "user"


def _fetch_user_by_id(user_id: str) -> Optional[AuthenticatedUser]:
    engine = get_admin_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT id, email, username, full_name, role, is_active
                FROM users
                WHERE id = :uid;
                """
            ),
            {"uid": user_id},
        ).fetchone()
    if not row or not row.is_active:
        return None
    return AuthenticatedUser(
        id=row.id,
        email=row.email,
        username=row.username,
        full_name=row.full_name or "",
        role=row.role or "user",
    )


def get_optional_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> Optional[AuthenticatedUser]:
    """Extract authenticated user from the Bearer header if provided."""
    token = creds.credentials if creds else None
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        sub = payload.get("sub")
        if not sub:
            return None
        return _fetch_user_by_id(str(sub))
    except jwt.PyJWTError:
        return None


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """Require a valid authenticated JWT token."""
    token = creds.credentials if creds else None
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired.")
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.")

    user = _fetch_user_by_id(str(payload.get("sub", "")))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account inactive or missing.")
    return user


def require_project_access(
    project_id: str,
    user: Optional[AuthenticatedUser],
    min_permission: str = "viewer",
) -> str:
    """Verify user permission against project ownership and sharing roles on the backend."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        proj = conn.execute(
            text("SELECT id, owner_id, is_public_demo FROM projects WHERE id = :pid;"),
            {"pid": project_id},
        ).fetchone()

        if not proj:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")

        if user and (user.role == "admin" or proj.owner_id == user.id):
            return "owner"

        member_perm = user and conn.execute(
            text(
                """
                SELECT permission FROM project_members
                WHERE project_id = :pid AND user_id = :uid;
                """
            ),
            {"pid": project_id, "uid": user.id},
        ).scalar()

    if proj.is_public_demo and min_permission == "viewer" and settings.ALLOW_PUBLIC_DEMO_READS:
        return member_perm or "viewer"
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    if not member_perm:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this project.")

    if ROLE_RANK.get(member_perm, 0) < ROLE_RANK.get(min_permission, 1):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires '{min_permission}' project permission (current: '{member_perm}').",
        )
    return member_perm


def get_accessible_aoi_ids(user: Optional[AuthenticatedUser]) -> Set[str]:
    """Return the set of AOI IDs the current user (or public demo session) may access."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        if user and user.role == "admin":
            rows = conn.execute(text("SELECT aoi_id FROM aois;")).fetchall()
            return {r[0] for r in rows}

        if user:
            rows = conn.execute(
                text(
                    """
                    SELECT DISTINCT a.aoi_id
                    FROM aois a
                    LEFT JOIN projects p ON a.project_id = p.id
                    LEFT JOIN project_members pm ON p.id = pm.project_id AND pm.user_id = :uid
                    WHERE p.owner_id = :uid
                       OR pm.user_id = :uid
                       OR (COALESCE(p.is_public_demo, FALSE) = TRUE AND :allow_public = TRUE)
                       OR (a.project_id IS NULL AND
                           (a.owner_id = :uid OR (a.owner_id IS NULL AND :allow_public = TRUE)));
                    """
                ),
                {"uid": user.id, "allow_public": settings.ALLOW_PUBLIC_DEMO_READS},
            ).fetchall()
            return {r[0] for r in rows}

        # Anonymous access permitted ONLY for public demo AOIs when enabled
        if settings.ALLOW_PUBLIC_DEMO_READS:
            rows = conn.execute(
                text(
                    """
                    SELECT DISTINCT a.aoi_id
                    FROM aois a
                    LEFT JOIN projects p ON a.project_id = p.id
                    WHERE p.is_public_demo = TRUE
                       OR (a.project_id IS NULL AND a.owner_id IS NULL);
                    """
                )
            ).fetchall()
            return {r[0] for r in rows}

    return set()


def check_aoi_access(aoi_id: str, user: Optional[AuthenticatedUser], require_write: bool = False) -> None:
    """Enforce backend ownership / permission check before accessing or mutating an AOI."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT a.aoi_id, a.owner_id, a.project_id, p.owner_id AS proj_owner_id,
                       COALESCE(p.is_public_demo, FALSE) AS is_public_demo
                FROM aois a
                LEFT JOIN projects p ON a.project_id = p.id
                WHERE a.aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found.")

    if row.project_id:
        require_project_access(
            row.project_id,
            user,
            min_permission="editor" if require_write else "viewer",
        )
        return

    if not require_write and row.owner_id is None and settings.ALLOW_PUBLIC_DEMO_READS:
        return

    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    if user.role == "admin" or row.owner_id == user.id or row.proj_owner_id == user.id:
        return

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Access denied to AOI '{aoi_id}'.")


def can_write_aoi(aoi_id: str, user: Optional[AuthenticatedUser]) -> bool:
    if user is None:
        return False
    try:
        check_aoi_access(aoi_id, user, require_write=True)
    except HTTPException as exc:
        if exc.status_code not in (401, 403):
            raise
        return False
    return True
