"""Append-only JSONL audit log, identical record shape for A5 and A6."""

import hashlib
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.http_shape import canonical_dumps
from policy.engine import Decision


def args_digest(args: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_dumps(args).encode()).hexdigest()


class AuditLog:
    """One line per decision. Flushed after each append, not fsynced (same for both arms)."""

    def __init__(self, path: Path, arm: str, clock: Callable[[], float] = time.time) -> None:
        self._arm = arm
        self._clock = clock
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = path.open("a", encoding="utf-8")

    def record(self, tool: str, args: dict[str, Any], decision: Decision) -> None:
        line = json.dumps(
            {
                "ts": self._clock(),
                "arm": self._arm,
                "tool": tool,
                "args_sha256": args_digest(args),
                "allowed": decision.allowed,
                "rule": decision.rule,
            },
            separators=(",", ":"),
        )
        with self._lock:
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self) -> None:
        self._fh.close()
