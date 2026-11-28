"""`python -m harness.bench --profile local` — one command, one full run (METHODOLOGY M11).

Order: lab up -> conformance gate -> interleaved blocks -> client footprint -> tokens (RQ2)
-> raw parquet + meta.json -> REPORT.md. Any conformance mismatch aborts before measuring.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from arms.base import Arm, Endpoints
from arms.registry import ARM_PATHS, make_arm
from harness import calibration, conformance, footprint, tokens
from harness.capture import CONTROL_PATH
from harness.config import BenchConfig, Profile, for_profile
from harness.lab import Lab, NetemConfig
from harness.live import LiveLog
from harness.meta import environment, run_id
from harness.runner import WORKLOAD, Cell, cells, run_blocks

REPO_ROOT = Path(__file__).resolve().parent.parent


# What the per-block probe calls; its own name so tests can change it without touching WORKLOAD.
PROBE_CALLS = WORKLOAD


class ConformanceError(RuntimeError):
    pass


async def with_arms[T](endpoints: Endpoints, names: tuple[str, ...], fn: Callable[[dict[str, Arm]], Awaitable[T]]) -> T:
    """Set arms up in order, run `fn`, tear down in reverse order in the same task (SPEC D16)."""
    arms: dict[str, Arm] = {}
    try:
        for name in names:
            arm = make_arm(name, endpoints)
            await arm.setup()
            arms[name] = arm
        return await fn(arms)
    finally:
        for arm in reversed(list(arms.values())):
            await arm.teardown()


def write_parquet(path: Path, rows: list[dict[str, Any]]) -> None:
    if rows:
        pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


async def _measure(config: BenchConfig, lab: Lab, run_dir: Path, live: LiveLog) -> dict[str, Any]:
    def set_payload(p: str) -> None:
        lab.set_controls(payload=p)

    async def arm_servers(cell: Cell, block: int, count: int) -> None:
        async with httpx.AsyncClient(timeout=10) as http:
            for role in ARM_PATHS[cell.arm]:
                if role in lab.server_urls:
                    await http.post(lab.server_urls[role] + CONTROL_PATH, json={"block": block, "count": count})

    async def body(arms: dict[str, Arm]) -> dict[str, Any]:
        live.emit({"type": "phase", "name": "conformance"})
        report = await conformance.check(arms, set_payload)
        (run_dir / "conformance.json").write_text(json.dumps(report.to_dict(), indent=2))
        live.emit(
            {
                "type": "conformance",
                "ok": report.ok,
                "checks": report.checks,
                "mismatches": [asdict(m) for m in report.mismatches[:5]],
            }
        )
        if not report.ok:
            raise ConformanceError(f"conformance failed: {report.mismatches[:5]}")
        print(f"conformance ok: {report.checks} checks, 0 mismatches", flush=True)
        live.emit({"type": "phase", "name": "measuring"})

        async def probe(cell: Cell, block: int) -> None:
            """One untimed call through the arm itself, before warm-up; captured hop by hop."""
            if config.capture:
                await arm_servers(cell, block, 1)
            tool, args = PROBE_CALLS[block % len(PROBE_CALLS)]
            error = ""
            t0 = time.perf_counter()
            try:
                await arms[cell.arm].call(tool, args)
            except Exception as exc:  # noqa: BLE001 - recorded in the sample, never raised
                error = type(exc).__name__
            ms = (time.perf_counter() - t0) * 1000
            if config.capture:
                await arm_servers(cell, block, 0)  # a hop the call never reached must not capture a later call
            live.emit(
                {
                    "type": "sample",
                    "block": block,
                    "arm": cell.arm,
                    "payload": cell.payload,
                    "concurrency": cell.concurrency,
                    "tool": tool,
                    "args": args,
                    "ms": ms,
                    "error": error,
                }
            )

        progress = lambda line: print(line, flush=True)  # noqa: E731
        out = await run_blocks(config, arms, set_payload, lab.server_pids, progress, live=live, probe=probe)
        return asdict(out)

    return await with_arms(lab.endpoints, config.arms, body)


def _sensitivity_servers(config: BenchConfig) -> dict[str, bool]:
    """Extra servers the lab starts only when their sensitivity arm is selected."""
    return {
        "json_mcp": "A4j" in config.arms,
        "hl_mcp": "A4h" in config.arms,
        "legacy_mcp": "A4l" in config.arms,
        "nginx": "A1n" in config.arms or "A4n" in config.arms,
    }


def _footprint(config: BenchConfig, lab: Lab) -> list[dict[str, Any]]:
    lab.set_controls(payload="small")
    rows = []
    for arm in config.arms:
        for rep in range(config.footprint_repeats):
            rows.append({**footprint.measure(arm, lab.endpoints, config.footprint_calls), "repeat": rep})
    return rows


def _tokens(config: BenchConfig, run_dir: Path, provider_tokens: bool) -> list[dict[str, Any]]:
    provider_count = None
    if provider_tokens:
        from llm.providers import AnthropicProvider

        provider_count = AnthropicProvider().count_tool_tokens
    rows: list[dict[str, Any]] = []
    for size in config.token_sizes:
        with Lab(run_dir / f"tokens_{size}", size=size, **_sensitivity_servers(config)) as lab:
            rows += asyncio.run(
                with_arms(
                    lab.endpoints, config.arms, lambda a, s=size: tokens.collect(a, s, provider_count=provider_count)
                )
            )
    return rows


def run_bench(config: BenchConfig, results_root: Path, provider_tokens: bool = False) -> Path:
    if "A0" not in config.arms:
        raise ValueError("A0 is required: every overhead is a delta over A0 and conformance is checked against it")
    run_dir = results_root / run_id(config.label)
    run_dir.mkdir(parents=True)
    live = LiveLog(run_dir / "live.jsonl")
    try:
        _run(config, run_dir, live, provider_tokens)
    except BaseException as exc:
        live.emit({"type": "failed", "error": type(exc).__name__, "message": str(exc)[:500]})
        raise
    live.emit({"type": "done"})
    return run_dir


def _run(config: BenchConfig, run_dir: Path, live: LiveLog, provider_tokens: bool) -> None:
    impl = os.environ.get("NETEM_IMPL", "builtin")
    netem = NetemConfig(impl=impl, at=config.netem_at) if config.netem else None  # type: ignore[arg-type]
    # The manifest's file name only: its full path would put the local user's home directory in the results.
    recorded = replace(config, remote_tools=Path(config.remote_tools).name if config.remote_tools else "")
    meta: dict[str, Any] = {"run_id": run_dir.name, "config": asdict(recorded), "environment": environment()}
    meta["workload"] = [list(w) for w in WORKLOAD]
    live.emit(
        {
            "type": "run",
            "run_id": run_dir.name,
            "label": config.label,
            "profile": config.profile,
            "arms": list(config.arms),
            "payloads": list(config.payloads),
            "concurrency": list(config.concurrency),
            "rounds": config.rounds,
            "blocks": config.rounds * len(cells(config)),
            "commit": meta["environment"]["git_commit"],
            "tls": config.tls,
            "tool_latency_ms": config.tool_latency_ms,
        }
    )

    options = {"netem": netem, "tls": config.tls, "capture": config.capture, **_sensitivity_servers(config)}
    if config.remote_tools:
        if netem is not None:
            raise ValueError("--remote-tools crosses a real network; use --profile local")
        manifest = json.loads(Path(config.remote_tools).read_text())
        options["remote"] = manifest
        meta["remote_tools"] = {k: v for k, v in manifest.items() if k != "ca_pem"}
    with Lab(run_dir, size=config.catalogue_size, **options) as lab:  # type: ignore[arg-type]
        if config.tool_latency_ms:
            lab.set_controls(latency_ms=config.tool_latency_ms, jitter_ms=config.tool_jitter_ms)
        meta["netem_impl"] = lab.netem_impl
        meta["netem"] = asdict(netem) if netem else None
        out = asyncio.run(_measure(config, lab, run_dir, live))
        live.emit({"type": "phase", "name": "footprint"})
        print("measuring client footprint...", flush=True)
        foot = _footprint(config, lab)
        live.emit({"type": "phase", "name": "calibration"})
        print("calibrating HTTP client floors...", flush=True)
        calib = asyncio.run(calibration.run(lab.endpoints.backend_url, config.measured_per_round, config.warmup))
    meta["block_order"] = out["order"]
    live.emit({"type": "phase", "name": "tokens"})
    print("counting tokens...", flush=True)
    tok = _tokens(config, run_dir, provider_tokens)

    write_parquet(run_dir / "raw.parquet", out["calls"])
    write_parquet(run_dir / "blocks.parquet", out["blocks"])
    write_parquet(run_dir / "rss.parquet", out["rss"])
    write_parquet(run_dir / "footprint.parquet", foot)
    write_parquet(run_dir / "tokens.parquet", tok)
    write_parquet(run_dir / "calibration.parquet", calib)
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    from report.build import build

    live.emit({"type": "phase", "name": "report"})
    build(run_dir)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="toolbench-x benchmark run")
    parser.add_argument("--profile", choices=["local", "netem", "netem-remote", "smoke"], default="local")
    parser.add_argument("--results", type=Path, default=REPO_ROOT / "results")
    parser.add_argument("--arms", help="comma list, e.g. A0,A1,A4")
    parser.add_argument("--measured", type=int, help="measured calls per cell (total over rounds)")
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--warmup", type=int)
    parser.add_argument("--concurrency", help="comma list, e.g. 1,8,32")
    parser.add_argument("--payloads", help="comma list of small,medium,large")
    parser.add_argument("--tls", action="store_true", help="every lab server serves HTTPS (test CA per run)")
    parser.add_argument("--tool-latency-ms", type=float, help="time the backend spends in each tool call")
    parser.add_argument("--tool-jitter-ms", type=float, help="uniform jitter around --tool-latency-ms")
    parser.add_argument(
        "--remote-tools", help="manifest of a tool side on another machine (python -m harness.toolside)"
    )
    parser.add_argument(
        "--no-capture", action="store_true", help="no per-block probe capture (live.jsonl is still written)"
    )
    parser.add_argument(
        "--provider-tokens", action="store_true", help="also count with Anthropic count_tokens (needs a key)"
    )
    return parser


def config_from_args(argv: list[str] | None = None) -> BenchConfig:
    a = _parser().parse_args(argv)
    profile: Profile = a.profile
    overrides: dict[str, Any] = {}
    if a.arms:
        overrides["arms"] = tuple(a.arms.split(","))
    if a.measured:
        overrides["measured_per_cell"] = a.measured
    if a.rounds:
        overrides["rounds"] = a.rounds
    if a.warmup is not None:
        overrides["warmup"] = a.warmup
    if a.concurrency:
        overrides["concurrency"] = tuple(int(c) for c in a.concurrency.split(","))
    if a.payloads:
        overrides["payloads"] = tuple(a.payloads.split(","))
    if a.tls:
        overrides["tls"] = True
    if a.tool_latency_ms:
        overrides["tool_latency_ms"] = a.tool_latency_ms
    if a.tool_jitter_ms:
        overrides["tool_jitter_ms"] = a.tool_jitter_ms
    if a.no_capture:
        overrides["capture"] = False
    if a.remote_tools:
        overrides["remote_tools"] = a.remote_tools
    return replace(for_profile(profile), **overrides)


def main(argv: list[str] | None = None) -> None:
    a = _parser().parse_args(argv)
    run_dir = run_bench(config_from_args(argv), a.results, a.provider_tokens)
    print(f"done: {run_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
