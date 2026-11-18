"""Interleaved block runner: warm-up, measured calls, RSS sampling, raw rows (METHODOLOGY M3–M6)."""

import asyncio
import gc
import os
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from arms.base import Arm
from harness.config import BenchConfig
from harness.rss import RssSampler

if TYPE_CHECKING:
    from harness.live import LiveLog

# Fixed read-only rotation, identical for every arm (SPEC §8).
WORKLOAD: tuple[tuple[str, dict[str, Any]], ...] = (
    ("search_articles", {"query": "vpn drops on hotel wifi", "limit": 3}),
    ("get_device_status", {"device_id": "DEV-40721"}),
    ("get_license", {"license_key": "LIC-9QX2-7KDM"}),
)


@dataclass(frozen=True)
class Cell:
    arm: str
    payload: str
    concurrency: int


def cells(config: BenchConfig) -> list[Cell]:
    return [Cell(a, p, c) for a in config.arms for p in config.payloads for c in config.concurrency]


def schedule(all_cells: list[Cell], rounds: int, seed: int) -> list[list[Cell]]:
    """One independently shuffled order of every cell per round (M6)."""
    out = []
    for r in range(rounds):
        order = list(all_cells)
        random.Random(seed * 1000 + r).shuffle(order)
        out.append(order)
    return out


@dataclass(frozen=True)
class CallResult:
    seq: int
    tool: str
    latency_ns: int
    ok: bool
    error: str


async def run_phase(arm: Arm, n: int, concurrency: int, seq0: int = 0) -> tuple[list[CallResult], int]:
    """`n` calls from `concurrency` workers sharing one arm. Returns results and wall time (ns)."""
    results: list[CallResult | None] = [None] * n
    next_i = 0

    async def worker() -> None:
        nonlocal next_i
        while next_i < n:
            i = next_i
            next_i += 1
            tool, args = WORKLOAD[(seq0 + i) % len(WORKLOAD)]
            t0 = time.perf_counter_ns()
            try:
                await arm.call(tool, args)
                ok, err = True, ""
            except Exception as exc:  # noqa: BLE001 - recorded, never hidden
                ok, err = False, type(exc).__name__
            results[i] = CallResult(seq0 + i, tool, time.perf_counter_ns() - t0, ok, err)

    start = time.perf_counter_ns()
    await asyncio.gather(*(worker() for _ in range(min(concurrency, n))))
    wall = time.perf_counter_ns() - start
    return [r for r in results if r is not None], wall


@dataclass
class RunOutput:
    calls: list[dict[str, Any]]
    blocks: list[dict[str, Any]]
    rss: list[dict[str, Any]]
    order: list[list[dict[str, Any]]]


async def run_blocks(
    config: BenchConfig,
    arms: dict[str, Arm],
    set_payload: Callable[[str], Any],
    pids: Callable[[], dict[str, int]],
    progress: Callable[[str], None] = print,
    live: "LiveLog | None" = None,
    probe: Callable[[Cell, int], Awaitable[None]] | None = None,
) -> RunOutput:
    """`probe(cell, block)` runs before each block's warm-up (untimed); `live` gets one event per block."""
    from harness.live import block_event

    plan = schedule(cells(config), config.rounds, config.seed)
    out = RunOutput([], [], [], [[asdict(c) for c in rnd] for rnd in plan])
    block = 0
    for rnd, order in enumerate(plan):
        for cell in order:
            set_payload(cell.payload)
            arm = arms[cell.arm]
            gc.collect()
            if probe is not None:
                await probe(cell, block)
            await run_phase(arm, config.warmup, cell.concurrency)
            sampler_pids = {**pids(), **arm.server_pids(), "harness": os.getpid()}
            with RssSampler(sampler_pids) as sampler:
                results, wall = await run_phase(arm, config.measured_per_round, cell.concurrency)
            base = {"round": rnd, "block": block, **asdict(cell)}
            out.calls.extend({**base, **asdict(r)} for r in results)
            ok = sum(r.ok for r in results)
            out.blocks.append(
                {**base, "n": len(results), "ok": ok, "wall_ns": wall, "throughput_rps": len(results) / (wall / 1e9)}
            )
            out.rss.extend({**base, **asdict(s)} for s in sampler.stats())
            if live is not None:
                live.emit(block_event(cell, rnd, block, results, wall))
            progress(
                f"round {rnd + 1}/{config.rounds} block {block + 1}: "
                f"{cell.arm} {cell.payload} c={cell.concurrency} ok={ok}/{len(results)}"
            )
            block += 1
    return out
