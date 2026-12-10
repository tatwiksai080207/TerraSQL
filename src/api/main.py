from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from src.api.deps import limiter, redact_secrets
from src.api.v1_compat import router as v1_compat_router
from src.api.v2 import analysis as v2_analysis
from src.api.v2 import analytics as v2_analytics
from src.api.v2 import aois as v2_aois
from src.api.v2 import auth as v2_auth
from src.api.v2 import bookmarks as v2_bookmarks
from src.api.v2 import chat as v2_chat
from src.api.v2 import detection as v2_detection
from src.api.v2 import exports as v2_exports
from src.api.v2 import features as v2_features
from src.api.v2 import health as v2_health
from src.api.v2 import imagery as v2_imagery
from src.api.v2 import jobs as v2_jobs
from src.api.v2 import layers as v2_layers
from src.api.v2 import projects as v2_projects
from src.api.v2 import saved_items as v2_saved_items
from src.api.v2 import tiles as v2_tiles
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_optional_user
from src.config import settings

logger = logging.getLogger(__name__)

app = FastAPI(
    title="TerraSQL 2.0 GeoAI Platform API",
    description="Production Full-Stack GeoAI Platform: Open-Vocabulary Vision Segmentation, Topologically Clean PostGIS, and Conversational Spatial SQL",
    version="2.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def safe_global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return structured, secret-redacted JSON errors for unhandled server exceptions."""
    logger.exception("Unhandled error during %s %s: %s", request.method, request.url.path, redact_secrets(str(exc)))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error."},
    )


@app.get("/api/v2/crops/{aoi_id}/{filename}", tags=["Vision Inspection"])
def get_detection_crop(
    aoi_id: str,
    filename: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> FileResponse:
    """Serve a detection crop thumbnail safely scoped to CROPS_DIR and AOI permissions."""
    if "/" in aoi_id or "\\" in aoi_id or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid crop path parameter.")
    check_aoi_access(aoi_id, user, require_write=False)

    crops_root = Path(settings.CROPS_DIR).resolve()
    aoi_root = (crops_root / aoi_id).resolve()
    target = (aoi_root / filename).resolve()
    try:
        aoi_root.relative_to(crops_root)
        target.relative_to(aoi_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid crop path.") from exc

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Crop thumbnail not found.")

    return FileResponse(path=str(target), media_type="image/png", headers={"Cache-Control": "private, no-store"})


# Mount versioned TerraSQL 2.0 routers + preserved TerraSQL 1.0 compatibility router
app.include_router(v1_compat_router)
app.include_router(v2_health.router)
app.include_router(v2_auth.router)
app.include_router(v2_projects.router)
app.include_router(v2_aois.router)
app.include_router(v2_layers.router)
app.include_router(v2_bookmarks.router)
app.include_router(v2_jobs.router)
app.include_router(v2_tiles.router)
app.include_router(v2_detection.router)
app.include_router(v2_features.router)
app.include_router(v2_chat.router)
app.include_router(v2_analysis.router)
app.include_router(v2_imagery.router)
app.include_router(v2_analytics.router)
app.include_router(v2_exports.router)
app.include_router(v2_saved_items.router)
