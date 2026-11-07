"""Per-arm client footprint: cold start and client RSS, each in a fresh child process (M8).

Parent: `measure(arm, endpoints, ...)` spawns `python -m harness.footprint --child ...` and
times spawn -> the child's "FIRST" line (printed right after its first successful call).
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import psutil

from arms.base import Endpoints
from harness.rss import tree_rss

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = ("get_license", {"license_key": "LIC-9QX2-7KDM"})


def measure(arm: str, endpoints: Endpoints, calls: int, timeout: float = 120.0) -> dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "harness.footprint",
        "--child",
        "--arm",
        arm,
        "--endpoints",
        json.dumps(asdict(endpoints)),
        "--calls",
        str(calls),
    ]
    t0 = time.perf_counter_ns()
    proc = subprocess.Popen(cmd, cwd=REPO_ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    assert proc.stdout is not None
    cold_ns: int | None = None
    result: dict[str, Any] = {}
    deadline = time.monotonic() + timeout
    for line in proc.stdout:
        if line.startswith("FIRST") and cold_ns is None:
            cold_ns = time.perf_counter_ns() - t0
        elif line.startswith("RESULT "):
            result = json.loads(line[len("RESULT ") :])
        if time.monotonic() > deadline:
            proc.kill()
            break
    proc.wait(timeout=30)
    if cold_ns is None or not result:
        raise RuntimeError(f"footprint child for {arm} failed (exit {proc.returncode})")
    return {"arm": arm, "cold_start_ms": cold_ns / 1e6, **result}


async def _child(arm_name: str, endpoints: Endpoints, calls: int) -> dict[str, Any]:
    from arms.registry import make_arm

    arm = make_arm(arm_name, endpoints)
    await arm.setup()
    await arm.call(*PROBE)
    print("FIRST", flush=True)
    me = psutil.Process()
    rss_first = me.memory_info().rss
    for _ in range(calls):
        await arm.call(*PROBE)
    rss_after = me.memory_info().rss
    server_rss = {role: tree_rss(psutil.Process(pid)) for role, pid in arm.server_pids().items()}
    await arm.teardown()
    return {
        "client_rss_first_call_bytes": rss_first,
        "client_rss_after_calls_bytes": rss_after,
        "own_server_rss_bytes": sum(server_rss.values()),
        "calls": calls,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", action="store_true", required=True)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--endpoints", required=True)
    parser.add_argument("--calls", type=int, default=200)
    a = parser.parse_args()
    endpoints = Endpoints(**json.loads(a.endpoints))
    print("RESULT " + json.dumps(asyncio.run(_child(a.arm, endpoints, a.calls))), flush=True)


if __name__ == "__main__":
    main()
