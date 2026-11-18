"""One untimed probe call per block, captured at every lab-owned hop of the arm's path."""

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

import harness.bench as bench
from arms.registry import ARM_PATHS, ARMS, SENSITIVITY_ARMS
from harness.bench import run_bench
from harness.config import for_profile
from harness.lab import SERVER_ROLES

TINY = replace(
    for_profile("smoke"),
    arms=("A0", "A1", "A4", "A5", "A6"),
    payloads=("small",),
    concurrency=(1, 8),
    measured_per_cell=20,
    rounds=2,
    warmup=2,
    token_sizes=(10,),
    footprint_repeats=1,
    footprint_calls=2,
)


def _lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _samples(run_dir: Path) -> list[dict]:
    return [e for e in _lines(run_dir / "live.jsonl") if e["type"] == "sample"]


def test_every_arm_has_a_path_of_known_roles() -> None:
    assert set(ARM_PATHS) == set(ARMS) | set(SENSITIVITY_ARMS)
    assert all(path and set(path) <= SERVER_ROLES for path in ARM_PATHS.values())
    assert ARM_PATHS["A5"] == ("gateway", "mcp_http", "backend")


def test_each_block_captures_one_request_per_hop(tmp_path: Path) -> None:
    run_dir = run_bench(replace(TINY, capture=True), tmp_path)
    samples = _samples(run_dir)
    assert len(samples) == len(TINY.arms) * 2 * 2  # arms x concurrency levels x rounds
    captured = {
        role: _lines(run_dir / "capture" / f"{role}.jsonl") for role in ("backend", "mcp_http", "gateway", "sidecar")
    }
    for sample in samples:
        assert sample["error"] == ""
        for role in ARM_PATHS[sample["arm"]]:
            hits = [r for r in captured[role] if r["block"] == sample["block"]]
            assert len(hits) == 1, (sample["arm"], role, sample["block"])
    expected = Counter(role for s in samples for role in ARM_PATHS[s["arm"]])
    assert {role: len(rows) for role, rows in captured.items()} == dict(expected)


def test_a_failing_probe_is_recorded_and_the_run_continues(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    no_approval = ("transfer_license", {"license_key": "LIC-7F3A-22QK", "target_account": "CUS-20931"})
    monkeypatch.setattr(bench, "PROBE_CALLS", (no_approval,))
    run_dir = run_bench(replace(TINY, arms=("A0", "A5"), concurrency=(1,), capture=True), tmp_path)
    events = _lines(run_dir / "live.jsonl")
    assert events[-1]["type"] == "done"
    a5 = [s for s in _samples(run_dir) if s["arm"] == "A5"]
    assert a5 and all(s["error"] == "ToolDenied" for s in a5)
    gateway = _lines(run_dir / "capture" / "gateway.jsonl")
    assert {r["block"] for r in gateway} == {s["block"] for s in a5}


def test_capture_off_writes_no_capture_files(tmp_path: Path) -> None:
    run_dir = run_bench(replace(TINY, arms=("A0", "A4"), concurrency=(1,), capture=False), tmp_path)
    assert not (run_dir / "capture").exists()
    samples = _samples(run_dir)
    assert samples and all(s["ms"] > 0 for s in samples)
