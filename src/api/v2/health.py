from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from db.connection import test_connection
from src.config import settings
from src.workers.locks import get_gpu_lock_status

router = APIRouter(prefix="/api/v2", tags=["System & Health"])


@router.get("/health")
def v2_health() -> Dict[str, Any]:
    """Comprehensive TerraSQL 2.0 runtime health, database, Redis, GPU, and GRASS probe."""
    db_info = test_connection()
    gpu_status = get_gpu_lock_status()
    grass_bin = settings.resolved_grass_bin

    overall_healthy = bool(db_info.get("admin_connected") and db_info.get("readonly_connected"))
    return {
        "status": "healthy" if overall_healthy else "degraded",
        "version": "2.0.0",
        "database": db_info,
        "redis": {"connected": gpu_status["redis_connected"]},
        "gpu_lock": {"locked": gpu_status["locked"], "holder": gpu_status["holder"]},
        "gpu": gpu_status["gpu"],
        "grass_gis": {
            "available": grass_bin is not None,
            "executable": grass_bin,
        },
        "worker_mode": settings.WORKER_MODE,
    }


@router.get("/system/config")
def get_public_system_config() -> Dict[str, Any]:
    """Expose non-secret frontend configuration and quotas (never exposes keys or DB URIs)."""
    return {
        "app_name": "TerraSQL 2.0",
        "worker_mode": settings.WORKER_MODE,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "max_aoi_area_sqkm": settings.MAX_AOI_AREA_SQKM,
        "max_query_rows": settings.MAX_QUERY_ROWS,
        "grass_available": settings.resolved_grass_bin is not None,
        "cesium_ion_configured": bool(settings.resolved_cesium_ion_token),
        "geocoder_configured": bool(settings.GEOCODER_URL.strip()),
        "llm_provider": settings.LLM_PROVIDER,
        "llm_configured": bool(settings.LLM_API_KEY.strip() or settings.GEMINI_API_KEY.strip()),
        "allow_public_demo_reads": settings.ALLOW_PUBLIC_DEMO_READS,
        "vision_models": {
            "detector": settings.GDINO_MODEL_ID,
            "segmenter": settings.SAM_MODEL_ID,
            "verifier": f"RemoteCLIP-{settings.REMOTECLIP_VARIANT}",
            "sequential_vram_offload": settings.SEQUENTIAL_VRAM_OFFLOAD,
        },
    }
