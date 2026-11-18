"""Live event log for the dashboard: `<run_dir>/live.jsonl`, one JSON object per line.

Written only between timed phases (after a block, at a phase change), never during timed calls.
Event types: `run`, `phase`, `conformance`, `block`, `sample`, `done`, `failed`.
"""

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from harness.runner import CallResult, Cell


class LiveLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: dict[str, Any]) -> None:
        line = json.dumps({**event, "t": time.time()}, default=str)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()


def block_event(cell: Cell, rnd: int, block: int, results: list[CallResult], wall_ns: int) -> dict[str, Any]:
    ok_ms = np.array([r.latency_ns / 1e6 for r in results if r.ok])
    return {
        "type": "block",
        "round": rnd,
        "block": block,
        "arm": cell.arm,
        "payload": cell.payload,
        "concurrency": cell.concurrency,
        "n": len(results),
        "ok": int(ok_ms.size),
        "errors": dict(Counter(r.error for r in results if not r.ok)),
        "p50": float(np.percentile(ok_ms, 50)) if ok_ms.size else None,
        "p95": float(np.percentile(ok_ms, 95)) if ok_ms.size else None,
        "wall_ms": wall_ns / 1e6,
    }
