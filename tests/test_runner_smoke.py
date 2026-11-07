"""A whole run end to end at toy size: conformance gate, blocks, footprint, tokens, report."""

import json
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from harness.bench import run_bench
from harness.config import BenchConfig, for_profile
from harness.runner import Cell, cells, schedule

TINY = replace(
    for_profile("smoke"),
    payloads=("small",),
    concurrency=(1, 2),
    measured_per_cell=6,
    rounds=2,
    warmup=2,
    token_sizes=(10,),
    footprint_repeats=1,
    footprint_calls=2,
)


def test_schedule_shuffles_each_round_and_keeps_every_cell() -> None:
    plan = schedule(cells(BenchConfig()), rounds=3, seed=1)
    assert all(sorted(r, key=str) == sorted(cells(BenchConfig()), key=str) for r in plan)
    assert plan[0] != plan[1]
    assert schedule(cells(BenchConfig()), rounds=3, seed=1) == plan  # seeded, reproducible


def test_cells_cover_the_full_matrix() -> None:
    cfg = BenchConfig()
    assert len(cells(cfg)) == len(cfg.arms) * len(cfg.payloads) * len(cfg.concurrency)
    assert Cell("A0", "small", 1) in cells(cfg)


def test_a0_is_mandatory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="A0 is required"):
        run_bench(replace(TINY, arms=("A1",)), tmp_path)


def test_tiny_run_produces_raw_data_and_report(tmp_path: Path) -> None:
    run_dir = run_bench(TINY, tmp_path)
    assert json.loads((run_dir / "conformance.json").read_text())["ok"] is True
    raw = pq.read_table(run_dir / "raw.parquet").to_pylist()
    per_round = TINY.measured_per_round
    assert len(raw) == len(cells(TINY)) * TINY.rounds * per_round
    assert all(r["ok"] for r in raw)
    meta = json.loads((run_dir / "meta.json").read_text())
    assert meta["environment"]["packages"]["mcp"] == "2.3.0"
    assert len(meta["block_order"]) == TINY.rounds
    for name in ("blocks", "rss", "footprint", "tokens", "calibration"):
        assert (run_dir / f"{name}.parquet").exists(), name
    report = (run_dir / "REPORT.md").read_text(encoding="utf-8")
    for heading in ("## RQ1", "## RQ2", "## RQ3", "## RQ5", "## Threats to validity"):
        assert heading in report
    assert (run_dir / "rq1_p50_delta-light.svg").exists()
