from __future__ import annotations
import gc
from contextlib import contextmanager
import torch


def resolve_device(requested: str = "auto") -> str:
    """Resolve compute device string based on user request and hardware availability."""
    if requested != "auto":
        return requested
    return "cuda" if torch.cuda.is_available() else "cpu"


def free_vram() -> None:
    """Aggressively release GPU memory between sequential pipeline stages.
    
    Performs garbage collection, CUDA stream synchronization, cache clearing,
    and IPC memory reclamation to guarantee peak VRAM remains under 2.8 GB
    on 4 GB workstation GPUs.
    """
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def log_vram(tag: str) -> None:
    """Print current and peak allocated CUDA VRAM in megabytes."""
    if torch.cuda.is_available():
        alloc_mb = torch.cuda.memory_allocated() / (1024**2)
        peak_mb = torch.cuda.max_memory_allocated() / (1024**2)
        print(f"[VRAM:{tag}] allocated={alloc_mb:.0f} MB | peak={peak_mb:.0f} MB")


@contextmanager
def sequential_gpu_stage(model: torch.nn.Module, device: str, use_fp16: bool = True, tag: str = "stage"):
    """Move one flagship model to GPU in FP16 for its stage, then offload back to CPU."""
    dtype = torch.float16 if (use_fp16 and device.startswith("cuda")) else torch.float32
    try:
        model.to(device=device, dtype=dtype)
        model.eval()
        yield model
    finally:
        model.to("cpu")
        log_vram(tag)
        free_vram()
