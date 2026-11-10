"""Run metadata: environment, versions and hardware for every results file (METHODOLOGY M1)."""

import hashlib
import importlib.metadata
import platform
import socket
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

REPO_ROOT = Path(__file__).resolve().parent.parent
KEY_PACKAGES = (
    "mcp",
    "mcp-types",
    "utcp",
    "utcp-http",
    "httpx",
    "httpx2",
    "aiohttp",
    "fastapi",
    "starlette",
    "uvicorn",
    "pydantic",
    "anyio",
    "hdrhistogram",
    "numpy",
    "pyarrow",
    "tiktoken",
    "matplotlib",
    "psutil",
)


def cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if out.stdout.strip():
                return out.stdout.strip().splitlines()[0]
        except OSError:
            pass
    return platform.processor() or "unknown"


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(
            # results/ is excluded: the run's own output directory must not mark the code dirty.
            ["git", "status", "--porcelain", "--", ".", ":(exclude)results"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return out.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "") if out.returncode == 0 else "none"
    except OSError:
        return "none"


def package_versions() -> dict[str, str]:
    out = {}
    for name in KEY_PACKAGES:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = "absent"
    return out


def host_hash() -> str:
    return hashlib.sha256(socket.gethostname().encode()).hexdigest()[:6]


def machine_hash() -> str:
    """Identifies the machine itself, not its name: two VMs created with the same hostname
    share `host_hash` but not this. Linux machine-id where present, else the MAC-derived node id."""
    machine_id = Path("/etc/machine-id")
    raw = machine_id.read_text().strip() if machine_id.exists() else f"node-{uuid.getnode():012x}"
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def run_id(profile: str, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%SZ}-{profile}-{host_hash()}"


def environment() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    return {
        "python": sys.version.split()[0],
        "python_impl": platform.python_implementation(),
        "os": platform.platform(),
        "cpu_model": cpu_model(),
        "cores_logical": psutil.cpu_count(logical=True),
        "cores_physical": psutil.cpu_count(logical=False),
        "ram_bytes": vm.total,
        "packages": package_versions(),
        "git_commit": git_commit(),
        "host_hash": host_hash(),
        "machine_hash": machine_hash(),
        "boot_time_utc": datetime.fromtimestamp(psutil.boot_time(), UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
