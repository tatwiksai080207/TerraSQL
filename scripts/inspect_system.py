from __future__ import annotations
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def _run(cmd: list[str]) -> str | None:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=8)
        return out.strip()
    except Exception:
        return None


def _get_ram_gb() -> float:
    try:
        import psutil
        return round(psutil.virtual_memory().total / (1024**3), 2)
    except ImportError:
        pass

    if platform.system() == "Windows":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return round(stat.ullTotalPhys / (1024**3), 2)

    return -1.0


def inspect() -> dict:
    disk = shutil.disk_usage(Path.cwd())
    free_disk_gb = round(disk.free / (1024**3), 2)
    ram_gb = _get_ram_gb()

    gpu_name, gpu_vram_gb = "None", 0.0
    smi = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if smi:
        first_line = smi.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) == 2:
            gpu_name = parts[0]
            gpu_vram_gb = round(float(parts[1]) / 1024.0, 2)

    cuda_available = False
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
    except ImportError:
        cuda_available = False

    grass_bin = shutil.which("grass") or shutil.which("grass85") or shutil.which("grass84") or shutil.which("grass83")
    if not grass_bin and platform.system() == "Windows":
        candidates = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\grass85.bat"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\grass84.bat"),
            r"C:\OSGeo4W\bin\grass85.bat",
            r"C:\OSGeo4W\bin\grass84.bat",
            r"C:\OSGeo4W\bin\grass83.bat",
            r"C:\Program Files\GRASS GIS 8.5\grass85.bat",
            r"C:\Program Files\GRASS GIS 8.4\grass84.bat",
        ]
        for cand in candidates:
            if Path(cand).exists():
                grass_bin = cand
                break

    docker_running = False
    if shutil.which("docker"):
        info = _run(["docker", "info"])
        if info and "Server:" in info and "failed to connect" not in info:
            docker_running = True

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu": platform.processor() or "AMD64 Family 25",
        "ram_gb": ram_gb,
        "gpu_name": gpu_name,
        "gpu_vram_gb": gpu_vram_gb,
        "cuda_available": cuda_available,
        "python_version": sys.version.split()[0],
        "docker_available": shutil.which("docker") is not None,
        "docker_running": docker_running,
        "grass_available": grass_bin is not None,
        "grass_bin": grass_bin,
        "git_available": shutil.which("git") is not None,
        "free_disk_gb": free_disk_gb,
    }


if __name__ == "__main__":
    specs = inspect()
    print(json.dumps(specs, indent=2))
