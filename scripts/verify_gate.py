"""
Gate verification script for TerraSQL.
Verifies phase prerequisites, environment configuration, database availability,
CUDA acceleration, and required external artifacts before permitting transitions.
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


STATE_FILE = Path(".terrasql_state.json")
ENV_FILE = Path(".env")


def load_state() -> dict:
    if not STATE_FILE.exists():
        print("[FAIL] State file .terrasql_state.json does not exist.")
        sys.exit(1)
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[FAIL] Could not parse .terrasql_state.json: {e}")
        sys.exit(1)


def check_env() -> tuple[bool, str]:
    if not ENV_FILE.exists():
        return False, ".env file not found. Copy .env.example to .env and configure it."
    
    with open(ENV_FILE, "r", encoding="utf-8") as f:
        lines = f.readlines()

    api_key_found = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("LLM_API_KEY="):
            key = stripped.split("=", 1)[1].strip()
            if key and key != "REPLACE_WITH_YOUR_API_KEY" and len(key) > 5:
                api_key_found = True
                break

    if not api_key_found:
        return False, "LLM_API_KEY in .env is missing or set to placeholder value."

    return True, ".env is configured with a valid API key."


def check_docker() -> tuple[bool, str]:
    if not shutil.which("docker"):
        return False, "Docker CLI is not found on PATH."
    try:
        res = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=6,
        )
        if res.returncode == 0 and "Server:" in res.stdout and "failed to connect" not in res.stdout:
            return True, "Docker daemon is running."
        return False, "Docker daemon is not running. Please start Docker Desktop."
    except Exception as e:
        return False, f"Error checking Docker: {e}"


def check_cuda() -> tuple[bool, str]:
    try:
        import torch
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            return True, f"PyTorch CUDA is active on {name}."
        return False, "PyTorch is installed but CUDA is not available."
    except ImportError:
        return False, "PyTorch is not installed in the current environment."


def check_artifacts(required_artifacts: list[str]) -> tuple[bool, list[str]]:
    missing = []
    for item in required_artifacts:
        p = Path(item)
        if not p.exists():
            missing.append(item)
    return len(missing) == 0, missing


def verify_gate() -> bool:
    state = load_state()
    current_phase = state.get("current_completed_phase", -1)
    next_phase = state.get("next_phase", 0)
    print(f"[INFO] Current completed phase: {current_phase} | Target next phase: {next_phase}")

    all_passed = True

    # 1. Environment check
    env_ok, env_msg = check_env()
    print(f"[{'PASS' if env_ok else 'FAIL'}] Environment: {env_msg}")
    if not env_ok:
        all_passed = False

    # 2. Docker check
    docker_ok, docker_msg = check_docker()
    print(f"[{'PASS' if docker_ok else 'FAIL'}] Docker Service: {docker_msg}")
    if not docker_ok:
        all_passed = False

    # 3. CUDA check
    cuda_ok, cuda_msg = check_cuda()
    print(f"[{'PASS' if cuda_ok else 'FAIL'}] GPU Acceleration: {cuda_msg}")
    if not cuda_ok:
        all_passed = False

    # 4. Artifacts check
    req_artifacts = state.get("required_external_artifacts", [])
    if req_artifacts:
        art_ok, missing_art = check_artifacts(req_artifacts)
        if art_ok:
            print(f"[PASS] All {len(req_artifacts)} required external artifacts exist.")
        else:
            print(f"[FAIL] Missing external artifacts: {missing_art}")
            all_passed = False
    else:
        print("[PASS] No pending external artifacts required.")

    # 5. Pending manual actions check
    pending = state.get("pending_manual_actions", [])
    unresolved_mandatory = [a for a in pending if not a.get("optional", False)]
    if unresolved_mandatory:
        print(f"[WARN] There are {len(unresolved_mandatory)} mandatory pending manual actions:")
        for item in unresolved_mandatory:
            print(f"  - [{item.get('id')}] {item.get('description')}")
        all_passed = False
    elif pending:
        print(f"[INFO] Optional recommendations:")
        for item in pending:
            print(f"  - (Optional) [{item.get('id')}] {item.get('description')}")

    if all_passed:
        print("[SUCCESS] All automated gate checks passed for proceeding to next phase.")
        return True
    else:
        print("[BLOCKED] Prerequisite gate checks failed. Complete missing actions before proceeding.")
        return False


if __name__ == "__main__":
    success = verify_gate()
    sys.exit(0 if success else 1)
