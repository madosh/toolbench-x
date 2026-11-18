"""Dashboard server: run listing, live event stream, sample hops."""

import json
import os
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from dashboard.app import create_app
from dashboard.runs import list_runs, read_lines


def _write(path: Path, events: list[dict], partial: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(e) + "\n" for e in events) + partial
    path.write_text(text, encoding="utf-8", newline="\n")


def _run(results: Path, name: str, tail: list[dict], t0: float = 1000.0) -> Path:
    run_dir = results / name
    start = {"type": "run", "run_id": name, "label": "local", "blocks": 4, "t": t0}
    _write(run_dir / "live.jsonl", [start, {"type": "block", "block": 0, "arm": "A0", "t": t0 + 1}, *tail])
    return run_dir


@pytest.fixture
def results(tmp_path: Path) -> Path:
    root = tmp_path / "results"
    _run(root, "r-done", [{"type": "done", "t": 1002}], t0=1000)
    _run(root, "r-failed", [{"type": "failed", "error": "ConformanceError", "t": 2002}], t0=2000)
    _run(root, "r-live", [], t0=3000)
    _run(root / "sensitivity", "r-old-live", [], t0=500)
    (root / "reference" / "r-no-log").mkdir(parents=True)
    (root / "reference" / "r-no-log" / "meta.json").write_text("{}", encoding="utf-8")
    return root


def _by_id(results: Path, now: float) -> dict[str, str]:
    return {r.id: r.status for r in list_runs(results, now)}


def test_list_runs_reports_each_status(results: Path) -> None:
    live_mtime = (results / "r-live" / "live.jsonl").stat().st_mtime
    old = results / "sensitivity" / "r-old-live" / "live.jsonl"
    os.utime(old, (live_mtime - 601, live_mtime - 601))
    statuses = _by_id(results, now=live_mtime + 1)
    assert statuses == {
        "r-done": "done",
        "r-failed": "failed",
        "r-live": "live",
        "sensitivity/r-old-live": "stopped",
        "reference/r-no-log": "no live log",
    }
    assert _by_id(results, now=live_mtime + 601)["r-live"] == "stopped"


def test_list_runs_is_newest_first_and_counts_blocks(results: Path) -> None:
    runs = list_runs(results, now=time.time())
    assert runs[0].id == "r-live"
    done = next(r for r in runs if r.id == "r-done")
    assert (done.blocks_done, done.blocks_total, done.label) == (1, 4, "local")


def test_half_written_last_line_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "live.jsonl"
    _write(path, [{"type": "run"}, {"type": "block"}], partial='{"type": "do')
    events, offset = read_lines(path, 0)
    assert [e["type"] for e in events] == ["run", "block"]
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write('ne"}\n')
    more, _ = read_lines(path, offset)
    assert [e["type"] for e in more] == ["done"]


def test_events_stream_replays_a_finished_run(results: Path) -> None:
    client = TestClient(create_app(results))
    with client.stream("GET", "/api/events", params={"run": "r-done"}) as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        data = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]
    assert [e["type"] for e in data] == ["run", "block", "done"]


def test_sample_returns_hops_outermost_first(results: Path) -> None:
    run_dir = results / "r-done"
    for role in ("backend", "mcp_http", "gateway"):
        _write(run_dir / "capture" / f"{role}.jsonl", [{"block": 2, "role": role}, {"block": 3, "role": role}])
    resp = TestClient(create_app(results)).get("/api/sample", params={"run": "r-done", "block": 3, "arm": "A5"})
    assert resp.status_code == 200
    assert [h["role"] for h in resp.json()] == ["gateway", "mcp_http", "backend"]
    assert all(h["block"] == 3 for h in resp.json())


def test_run_ids_cannot_escape_the_results_folder(results: Path) -> None:
    client = TestClient(create_app(results))
    assert client.get("/api/events", params={"run": "../../etc"}).status_code == 400
    assert client.get("/api/sample", params={"run": "..", "block": 0, "arm": "A0"}).status_code == 400
    assert client.get("/api/events", params={"run": "nope"}).status_code == 404


def test_old_runs_without_live_log_do_not_break_the_listing(results: Path) -> None:
    resp = TestClient(create_app(results)).get("/api/runs")
    assert resp.status_code == 200
    assert {r["id"]: r["status"] for r in resp.json()}["reference/r-no-log"] == "no live log"


def test_page_is_self_contained(results: Path) -> None:
    resp = TestClient(create_app(results)).get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    html = resp.text
    for needle in ('id="bars"', 'id="calls"', 'id="detail"', "/api/events", "/api/sample", "/api/runs"):
        assert needle in html, needle
    for tag in ("<script src=", "<link ", "@import"):
        assert tag not in html, tag  # no external resources: works offline and on a VM
