"""live.jsonl: one JSON line per event, written between timed phases, read by the dashboard."""

import json
from dataclasses import replace
from pathlib import Path

from harness.bench import run_bench
from harness.config import for_profile
from harness.live import LiveLog, block_event
from harness.runner import CallResult, Cell

PHASES = ["conformance", "measuring", "footprint", "calibration", "tokens", "report"]

TINY = replace(
    for_profile("smoke"),
    arms=("A0", "A1"),
    payloads=("small",),
    concurrency=(1,),
    measured_per_cell=20,
    rounds=2,
    warmup=2,
    token_sizes=(10,),
    footprint_repeats=1,
    footprint_calls=2,
)


def _events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_emit_appends_one_json_line_per_event(tmp_path: Path) -> None:
    log = LiveLog(tmp_path / "live.jsonl")
    log.emit({"type": "phase", "name": "measuring"})
    log.emit({"type": "done"})
    events = _events(tmp_path / "live.jsonl")
    assert [e["type"] for e in events] == ["phase", "done"]
    assert all("t" in e for e in events)


def test_block_event_summarises_a_block() -> None:
    results = [
        CallResult(0, "get_license", 1_000_000, True, ""),
        CallResult(1, "get_license", 2_000_000, True, ""),
        CallResult(2, "get_license", 3_000_000, True, ""),
        CallResult(3, "get_license", 9_000_000, False, "ToolFailed"),
    ]
    event = block_event(Cell("A1", "small", 8), rnd=1, block=5, results=results, wall_ns=12_000_000)
    assert event["type"] == "block"
    assert (event["arm"], event["payload"], event["concurrency"], event["round"], event["block"]) == (
        "A1",
        "small",
        8,
        1,
        5,
    )
    assert event["n"] == 4
    assert event["ok"] == 3
    assert event["errors"] == {"ToolFailed": 1}
    assert event["p50"] == 2.0
    assert event["wall_ms"] == 12.0


def test_block_event_without_successes_has_no_percentiles() -> None:
    event = block_event(Cell("A0", "small", 1), 0, 0, [CallResult(0, "t", 5, False, "ToolFailed")], 5)
    assert event["p50"] is None
    assert event["p95"] is None


def test_smoke_run_writes_the_full_event_sequence(tmp_path: Path) -> None:
    run_dir = run_bench(TINY, tmp_path)
    events = _events(run_dir / "live.jsonl")
    kinds = [e["type"] for e in events]
    assert kinds[0] == "run"
    assert events[0]["blocks"] == 2 * 2
    assert events[0]["arms"] == ["A0", "A1"]
    assert [e["name"] for e in events if e["type"] == "phase"] == PHASES
    assert kinds.count("block") == 2 * 2
    assert kinds[-1] == "done"
    conformance = next(e for e in events if e["type"] == "conformance")
    assert conformance["ok"] is True
