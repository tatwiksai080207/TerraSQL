from __future__ import annotations

import logging
import re
from typing import Optional

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import text

from db.connection import get_admin_engine

logger = logging.getLogger(__name__)

limiter = Limiter(key_func=get_remote_address, default_limits=["120/minute"])

_SECRET_PATTERN = re.compile(
    r"(gsk_[A-Za-z0-9_\-]+|AIza[A-Za-z0-9_\-]+|AQ\.[A-Za-z0-9_\-]+|Bearer\s+[A-Za-z0-9\-_\.]+|postgresql\+psycopg://[^@\s]+@)",
    re.IGNORECASE,
)


def redact_secrets(message: str) -> str:
    """Strip any accidental API keys or database URIs before returning errors or writing logs."""
    return _SECRET_PATTERN.sub("[REDACTED]", str(message))


def record_audit_log(
    action: str,
    user_id: Optional[str] = None,
    project_id: Optional[str] = None,
    aoi_id: Optional[str] = None,
    status: str = "ok",
    detail: str = "",
    request: Optional[Request] = None,
) -> None:
    """Persist security and operational events cleanly to audit_logs."""
    ip_addr = ""
    if request is not None and request.client is not None:
        ip_addr = request.client.host or ""

    try:
        engine = get_admin_engine()
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO audit_logs (user_id, project_id, aoi_id, action, status, detail, ip_address)
                    VALUES (:uid, :pid, :aoi, :action, :status, :detail, :ip);
                    """
                ),
                {
                    "uid": user_id,
                    "pid": project_id,
                    "aoi": aoi_id,
                    "action": action[:100],
                    "status": status[:32],
                    "detail": redact_secrets(detail)[:1000],
                    "ip": ip_addr[:64],
                },
            )
    except Exception as exc:
        logger.warning("Failed to record audit log for action %s: %s", action, exc)
