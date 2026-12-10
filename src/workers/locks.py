from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

import redis
import torch

from src.config import settings

logger = logging.getLogger(__name__)

_GPU_LOCK_KEY = "terrasql:locks:gpu:rtx3050"
_GPU_META_KEY = "terrasql:locks:gpu:meta"
_LOCAL_GPU_RLOCK = threading.RLock()
_LOCAL_HOLDER: Optional[str] = None

_RELEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    redis.call("del", KEYS[2])
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


class GPULockTimeoutError(TimeoutError):
    """Raised when a GPU worker could not acquire exclusive VRAM lock within timeout."""


def _get_redis_client() -> Optional[redis.Redis]:
    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.5, socket_timeout=1.5)
        client.ping()
        return client
    except Exception:
        return None


@contextmanager
def acquire_gpu_lock(
    holder_id: Optional[str] = None,
    timeout_seconds: float = 300.0,
    lock_ttl_seconds: int = 1800,
    strict_redis: bool = False,
) -> Iterator[Dict[str, Any]]:
    """Acquire mutually exclusive access to the 4 GB GPU across threads and worker processes."""
    global _LOCAL_HOLDER

    token = f"{holder_id or 'worker'}:{os.getpid()}:{threading.get_ident()}:{uuid.uuid4().hex[:8]}"
    deadline = time.monotonic() + max(timeout_seconds, 0.1)

    acquired_local = _LOCAL_GPU_RLOCK.acquire(timeout=max(timeout_seconds, 0.1))
    if not acquired_local:
        raise GPULockTimeoutError(
            f"GPU lock busy in local process ({_LOCAL_HOLDER}); timed out after {timeout_seconds:.1f}s."
        )

    redis_client = _get_redis_client()
    acquired_redis = False
    if redis_client is None and strict_redis:
        _LOCAL_GPU_RLOCK.release()
        raise GPULockTimeoutError("Redis distributed GPU lock requested in strict mode, but Redis is unreachable.")

    try:
        if redis_client is not None:
            while time.monotonic() < deadline:
                if redis_client.set(_GPU_LOCK_KEY, token, nx=True, ex=lock_ttl_seconds):
                    acquired_redis = True
                    redis_client.set(_GPU_META_KEY, holder_id or token, ex=lock_ttl_seconds)
                    break
                time.sleep(0.25)

            if not acquired_redis:
                current_holder = redis_client.get(_GPU_META_KEY)
                holder_str = current_holder.decode("utf-8", errors="ignore") if current_holder else "unknown"
                raise GPULockTimeoutError(
                    f"GPU lock held by another worker ({holder_str}); timed out after {timeout_seconds:.1f}s."
                )

        _LOCAL_HOLDER = holder_id or token
        yield {
            "token": token,
            "holder": _LOCAL_HOLDER,
            "redis_backed": acquired_redis,
        }
    finally:
        _LOCAL_HOLDER = None
        if acquired_redis and redis_client is not None:
            try:
                redis_client.eval(_RELEASE_LUA, 2, _GPU_LOCK_KEY, _GPU_META_KEY, token)
            except Exception as exc:
                logger.warning("Failed releasing Redis GPU lock cleanly: %s", exc)
        _LOCAL_GPU_RLOCK.release()


def get_gpu_lock_status() -> Dict[str, Any]:
    """Inspect current GPU lock state, Redis connectivity, and CUDA VRAM telemetry."""
    redis_client = _get_redis_client()
    redis_connected = redis_client is not None
    redis_holder: Optional[str] = None
    redis_locked = False

    if redis_client is not None:
        try:
            redis_locked = bool(redis_client.exists(_GPU_LOCK_KEY))
            raw_meta = redis_client.get(_GPU_META_KEY)
            if raw_meta:
                redis_holder = raw_meta.decode("utf-8", errors="ignore")
        except Exception:
            redis_connected = False

    cuda_available = torch.cuda.is_available()
    vram_stats: Dict[str, Any] = {"cuda_available": cuda_available}
    if cuda_available:
        props = torch.cuda.get_device_properties(0)
        vram_stats.update({
            "device_name": props.name,
            "total_vram_mb": round(props.total_memory / (1024 * 1024), 1),
            "allocated_vram_mb": round(torch.cuda.memory_allocated(0) / (1024 * 1024), 1),
            "reserved_vram_mb": round(torch.cuda.memory_reserved(0) / (1024 * 1024), 1),
        })

    return {
        "locked": bool(_LOCAL_HOLDER is not None or redis_locked),
        "holder": _LOCAL_HOLDER or redis_holder,
        "redis_connected": redis_connected,
        "gpu": vram_stats,
    }
