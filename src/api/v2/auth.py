from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import limiter, record_audit_log
from src.auth.dependencies import AuthenticatedUser, get_current_user
from src.auth.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/v2/auth", tags=["Authentication"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=120)

    @field_validator("password")
    @classmethod
    def validate_bcrypt_password_length(cls, password: str) -> str:
        if len(password.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes in UTF-8.")
        return password


class LoginRequest(BaseModel):
    identifier: str = Field(..., description="Username or email address")
    password: str = Field(..., min_length=1, max_length=128)


class UserSettingsUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    settings_json: Optional[Dict[str, Any]] = None


@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
def register_user(request: Request, payload: RegisterRequest) -> Dict[str, Any]:
    """Register a new standard platform user account and create their starter project."""
    email = payload.email.strip().lower()
    username = payload.username.strip()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    if not _USERNAME_RE.match(username):
        raise HTTPException(
            status_code=422,
            detail="Username must be 3-32 characters containing letters, numbers, '_', '.', or '-'.",
        )

    user_id = f"usr_{uuid.uuid4().hex[:12]}"
    proj_id = f"proj_{uuid.uuid4().hex[:10]}"
    pw_hash = hash_password(payload.password)
    engine = get_admin_engine()

    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM users WHERE LOWER(email) = :email OR LOWER(username) = :uname LIMIT 1;"),
            {"email": email, "uname": username.lower()},
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email or username already exists.")

        conn.execute(
            text(
                """
                INSERT INTO users (id, email, username, password_hash, full_name, role, is_active)
                VALUES (:id, :email, :username, :pw_hash, :full_name, 'user', TRUE);
                """
            ),
            {
                "id": user_id,
                "email": email,
                "username": username,
                "pw_hash": pw_hash,
                "full_name": payload.full_name.strip(),
            },
        )

        conn.execute(
            text(
                """
                INSERT INTO projects (id, name, description, owner_id, is_public_demo)
                VALUES (:pid, :pname, :pdesc, :uid, FALSE);
                """
            ),
            {
                "pid": proj_id,
                "pname": f"{username}'s Workspace",
                "pdesc": "Default personal geospatial intelligence project.",
                "uid": user_id,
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
            {"pid": proj_id, "uid": user_id},
        )

    token = create_access_token(subject=user_id, username=username, role="user")
    record_audit_log(
        action="auth.register",
        user_id=user_id,
        project_id=proj_id,
        detail=f"Registered user {username}",
        request=request,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user_id,
            "email": email,
            "username": username,
            "full_name": payload.full_name.strip(),
            "role": "user",
        },
        "default_project_id": proj_id,
    }


@router.post("/login")
@limiter.limit("30/minute")
def login_user(request: Request, payload: LoginRequest) -> Dict[str, Any]:
    """Authenticate an existing user by username or email and return a signed JWT token."""
    ident = payload.identifier.strip().lower()
    engine = get_admin_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT id, email, username, password_hash, full_name, role, is_active, settings_json
                FROM users
                WHERE LOWER(email) = :ident OR LOWER(username) = :ident
                LIMIT 1;
                """
            ),
            {"ident": ident},
        ).fetchone()

    if not row or not verify_password(payload.password, row.password_hash):
        record_audit_log(
            action="auth.login",
            status="denied",
            detail=f"Invalid login attempt for {ident}",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")

    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled.")

    token = create_access_token(subject=row.id, username=row.username, role=row.role or "user")
    record_audit_log(action="auth.login", user_id=row.id, detail=f"Login by {row.username}", request=request)

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": row.id,
            "email": row.email,
            "username": row.username,
            "full_name": row.full_name or "",
            "role": row.role or "user",
            "settings": row.settings_json or {},
        },
    }


@router.get("/me")
def get_me(user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    """Return authenticated user profile and persisted settings."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        settings_json = conn.execute(
            text("SELECT settings_json FROM users WHERE id = :uid;"),
            {"uid": user.id},
        ).scalar()
    return {
        "user": {
            **user.model_dump(),
            "settings": settings_json or {},
        }
    }


@router.patch("/settings")
def update_user_settings(
    payload: UserSettingsUpdate,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Update user display name and persistent workspace preferences."""
    engine = get_admin_engine()
    with engine.begin() as conn:
        if payload.full_name is not None:
            conn.execute(
                text("UPDATE users SET full_name = :fn WHERE id = :uid;"),
                {"fn": payload.full_name.strip(), "uid": user.id},
            )
        if payload.settings_json is not None:
            conn.execute(
                text("UPDATE users SET settings_json = CAST(:s AS jsonb) WHERE id = :uid;"),
                {"s": json.dumps(payload.settings_json), "uid": user.id},
            )
        row = conn.execute(
            text("SELECT id, email, username, full_name, role, settings_json FROM users WHERE id = :uid;"),
            {"uid": user.id},
        ).fetchone()

    record_audit_log(action="auth.settings_update", user_id=user.id, request=request)
    return {
        "user": {
            "id": row.id,
            "email": row.email,
            "username": row.username,
            "full_name": row.full_name or "",
            "role": row.role or "user",
            "settings": row.settings_json or {},
        }
    }
