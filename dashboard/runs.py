"""Reading run folders for the dashboard: status, live events, captured hops."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from arms.registry import ARM_PATHS

RunStatus = Literal["live", "done", "failed", "stopped", "no live log"]
STALE_AFTER_S = 600
_GROUPS = ("reference", "sensitivity")


@dataclass(frozen=True)
class RunInfo:
    id: str
    label: str
    status: RunStatus
    started: float | None
    blocks_done: int
    blocks_total: int | None


def read_lines(path: Path, offset: int) -> tuple[list[dict[str, Any]], int]:
    """Complete JSON lines from byte `offset`; a half-written last line waits for the next call."""
    if not path.exists():
        return [], offset
    with path.open("rb") as fh:
        fh.seek(offset)
        data = fh.read()
    events: list[dict[str, Any]] = []
    end = data.rfind(b"\n") + 1
    for raw in data[:end].splitlines():
        if raw.strip():
            try:
                events.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
    return events, offset + end


def _run_dirs(results: Path) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    if not results.is_dir():
        return out
    for child in results.iterdir():
        if not child.is_dir():
            continue
        if child.name in _GROUPS:
            out += [(f"{child.name}/{d.name}", d) for d in child.iterdir() if d.is_dir()]
        else:
            out.append((child.name, child))
    return [(i, d) for i, d in out if (d / "live.jsonl").exists() or (d / "meta.json").exists()]


def _info(run_id: str, run_dir: Path, now: float) -> RunInfo:
    log = run_dir / "live.jsonl"
    if not log.exists():
        return RunInfo(run_id, run_dir.name, "no live log", None, 0, None)
    events, _ = read_lines(log, 0)
    start = next((e for e in events if e.get("type") == "run"), {})
    last = events[-1].get("type") if events else None
    status: RunStatus
    if last == "done":
        status = "done"
    elif last == "failed":
        status = "failed"
    elif now - log.stat().st_mtime > STALE_AFTER_S:
        status = "stopped"
    else:
        status = "live"
    blocks = sum(1 for e in events if e.get("type") == "block")
    return RunInfo(run_id, start.get("label", run_dir.name), status, start.get("t"), blocks, start.get("blocks"))


def list_runs(results: Path, now: float) -> list[RunInfo]:
    runs = [_info(run_id, d, now) for run_id, d in _run_dirs(results)]
    return sorted(runs, key=lambda r: (r.started or 0.0, r.id), reverse=True)


def resolve_run(results: Path, run_id: str) -> Path:
    """The run folder for an id; ValueError if it points outside `results`, FileNotFoundError if missing."""
    root = results.resolve()
    target = (root / run_id).resolve()
    if (
        run_id.startswith(("/", "\\"))
        or ".." in Path(run_id).parts
        or not target.is_relative_to(root)
        or target == root
    ):
        raise ValueError(f"bad run id: {run_id!r}")
    if not target.is_dir():
        raise FileNotFoundError(run_id)
    return target


def hops(run_dir: Path, block: int, arm: str) -> list[dict[str, Any]]:
    """Captured records for one block, ordered along the arm's path, outermost hop first."""
    out = []
    for role in ARM_PATHS.get(arm, ()):
        records, _ = read_lines(run_dir / "capture" / f"{role}.jsonl", 0)
        out += [r for r in records if r.get("block") == block][:1]
    return out
