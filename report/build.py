"""Generate REPORT.md + SVG charts from a run directory's parquet files only (METHODOLOGY M10).

python -m report results/<run_id>
"""

import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from harness.stats import Interval, compare_words, delta_ci, hdr_summary, overhead_words
from report import charts
from report.charts import Interval3

BASE = "A0"
PROTOCOL_PAIRS = (
    ("A1", "A4"),
    ("A6", "A5"),
    ("A1", "A3"),
    ("A1p", "A4"),
    ("A1p", "A1"),
    ("A4j", "A4"),
    ("A4h", "A4"),
    ("A4l", "A4"),
    ("A1n", "A4n"),
    ("A1n", "A1"),
    ("A4n", "A4"),
)
GOVERNANCE = (("UTCP + sidecar (A6 − A1)", "A1", "A6"), ("MCP + gateway (A5 − A4)", "A4", "A5"))
SURFACES = {
    "A0": "native (no protocol)",
    "A1": "UTCP",
    "A1p": "UTCP (pooled)",
    "A3": "MCP",
    "A4": "MCP",
    "A4j": "MCP (JSON responses)",
    "A4h": "MCP (MCPServer)",
    "A4l": "MCP 2025-11-25 (legacy)",
    "A5": "MCP",
    "A6": "UTCP",
    "A1n": "UTCP (via nginx)",
    "A4n": "MCP (via nginx)",
}


def _rows(path: Path) -> list[dict[str, Any]]:
    return pq.read_table(path).to_pylist() if path.exists() else []


class Latencies:
    """Raw per-call latencies (ms) and round labels, grouped by (arm, payload, concurrency)."""

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        groups: dict[tuple[str, str, int], tuple[list[float], list[int]]] = defaultdict(lambda: ([], []))
        self.errors: dict[tuple[str, str, int], int] = defaultdict(int)
        for r in calls:
            key = (r["arm"], r["payload"], r["concurrency"])
            if r["ok"]:
                groups[key][0].append(r["latency_ns"] / 1e6)
                groups[key][1].append(r["round"])
            else:
                self.errors[key] += 1
        self.data = {k: (np.array(v), np.array(rd)) for k, (v, rd) in groups.items()}

    def cells(self) -> list[tuple[str, int]]:
        return sorted(
            {(p, c) for _, p, c in self.data}, key=lambda pc: (["small", "medium", "large"].index(pc[0]), pc[1])
        )

    def arms(self) -> list[str]:
        return sorted({a for a, _, _ in self.data})

    def p50(self, arm: str, payload: str, conc: int) -> float:
        """Pooled median latency (ms) of one cell, or NaN when the cell is missing."""
        cell = self.data.get((arm, payload, conc))
        return float(np.percentile(cell[0], 50)) if cell is not None and cell[0].size else float("nan")

    def delta(self, arm: str, base: str, payload: str, conc: int, q: float) -> Interval | None:
        a, b = self.data.get((arm, payload, conc)), self.data.get((base, payload, conc))
        if a is None or b is None:
            return None
        return delta_ci(a[0], a[1], b[0], b[1], q)


def _fmt(x: float) -> str:
    return f"{x:.3f}"


def _ci(ci: Interval | None) -> str:
    if ci is None:
        return "—"
    if not math.isfinite(ci.lo):
        return f"{ci.point:+.3f} [one round: no interval]"
    return f"{ci.point:+.3f} [{ci.lo:+.3f}, {ci.hi:+.3f}]"


def _bar(label: str, ci: Interval) -> Interval3:
    """Chart mark for an interval; an unbounded one (single round) is drawn as its point only."""
    lo, hi = (ci.lo, ci.hi) if math.isfinite(ci.lo) else (ci.point, ci.point)
    return Interval3(label, ci.point, lo, hi)


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _throughput(blocks: list[dict[str, Any]]) -> dict[tuple[str, str, int], float]:
    acc: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    for b in blocks:
        acc[(b["arm"], b["payload"], b["concurrency"])].append(b["throughput_rps"])
    return {k: median(v) for k, v in acc.items()}


def section_rq1(lat: Latencies, blocks: list[dict[str, Any]], out_dir: Path) -> str:
    tput = _throughput(blocks)
    parts = [
        "## RQ1 — Transport overhead (delta over A0)",
        "",
        "Δ = percentile(arm) − percentile(A0) in **ms**, same payload and concurrency, taken inside "
        "each round and averaged over rounds; the 95% CI is a t-interval over those per-round deltas, "
        "so it reflects how much the result moves from round to round. A CI containing 0 reads "
        "*no measurable overhead*. Absolute HDR percentiles (all rounds pooled) are in the appendix.",
        "",
    ]
    facets50: dict[str, list[Interval3]] = {}
    for payload, conc in lat.cells():
        rows, f50 = [], []
        for arm in lat.arms():
            if arm == BASE:
                continue
            d50 = lat.delta(arm, BASE, payload, conc, 50)
            d95 = lat.delta(arm, BASE, payload, conc, 95)
            errs = lat.errors.get((arm, payload, conc), 0)
            rows.append(
                [
                    arm,
                    _ci(d50),
                    _ci(d95),
                    overhead_words(d50) if d50 else "—",
                    f"{tput.get((arm, payload, conc), float('nan')):.0f}",
                    str(errs),
                ]
            )
            if d50:
                f50.append(_bar(arm, d50))
        base_tput = tput.get((BASE, payload, conc), float("nan"))
        base_p50 = lat.p50(BASE, payload, conc)
        for row in rows:
            d = lat.delta(row[0], BASE, payload, conc, 50)
            row.insert(2, f"{100 * d.point / base_p50:+.0f}%" if d and base_p50 else "—")
        parts += [
            f"### payload={payload}, concurrency={conc}  (A0 p50 {base_p50:.2f} ms, throughput {base_tput:.0f} req/s)",
            "",
            _table(
                [
                    "arm",
                    "Δp50 ms [95% CI]",
                    "Δp50 as % of A0 p50",
                    "Δp95 ms [95% CI]",
                    "p50 reading",
                    "throughput req/s",
                    "errors",
                ],
                rows,
            ),
            "",
        ]
        parts += _protocol_comparisons(lat, payload, conc)
        facets50[f"{payload} · c={conc}"] = f50
    charts.interval_facets(out_dir / "rq1_p50_delta", facets50, "Δp50 vs A0 (ms)")
    parts.insert(
        4,
        charts.picture(
            "rq1_p50_delta", "p50 latency delta over A0 per arm with 95% CIs, one panel per payload and concurrency"
        )
        + "\n",
    )
    return "\n".join(parts)


def _protocol_comparisons(lat: Latencies, payload: str, conc: int) -> list[str]:
    lines = []
    for a, b in PROTOCOL_PAIRS:
        da, db = lat.delta(a, BASE, payload, conc, 50), lat.delta(b, BASE, payload, conc, 50)
        if da and db:
            lines.append(f"- p50: {compare_words(a, da, b, db)}")
    return [*lines, ""] if lines else []


def section_rq5(lat: Latencies, out_dir: Path) -> str:
    parts = [
        "## RQ5 — Governance parity: the cost of policy + audit",
        "",
        "Each governed arm is compared with its own ungoverned twin, so the delta isolates the "
        "added policy hop: A6 − A1 (UTCP + sidecar) and A5 − A4 (MCP + gateway). Same policy file, "
        "same decision function, same audit record.",
        "",
    ]
    rows, labels = [], []
    pairs: dict[str, list[Interval3]] = {name: [] for name, _, _ in GOVERNANCE}
    for payload, conc in lat.cells():
        cis = {name: lat.delta(gov, base, payload, conc, 50) for name, base, gov in GOVERNANCE}
        if any(v is None for v in cis.values()):
            continue
        (n1, c1), (n2, c2) = cis.items()
        assert c1 is not None and c2 is not None
        labels.append(f"{payload} · c={conc}")
        for name, ci in cis.items():
            assert ci is not None
            pairs[name].append(_bar(name, ci))
        verdict = (
            "no measurable difference"
            if c1.overlaps(c2)
            else ("UTCP + sidecar cheaper" if c1.point < c2.point else "MCP + gateway cheaper")
        )
        rows.append([payload, str(conc), _ci(c1), _ci(c2), verdict])
    if not rows:
        return "\n".join([*parts, "_Governance arms were not part of this run._", ""])
    charts.paired_intervals(
        out_dir / "rq5_governance", labels, pairs, "Δp50 added by the policy hop (ms)", "Cost of governance, p50"
    )
    parts += [
        charts.picture(
            "rq5_governance", "p50 latency added by the policy layer, UTCP sidecar vs MCP gateway, with 95% CIs"
        ),
        "",
        _table(["payload", "c", "A6 − A1 Δp50 ms", "A5 − A4 Δp50 ms", "reading"], rows),
        "",
    ]
    negative = sorted({name for name, intervals in pairs.items() for i in intervals if i.hi < 0})
    if negative:
        parts += [
            f"> **Negative governance cost ({', '.join(negative)}).** The governed path was *faster* than its "
            "ungoverned twin in some cells. A policy hop also changes connection behaviour: the proxy keeps "
            "pooled keep-alive connections to its upstream, while the bare client may open a new one per call "
            "(see the session-per-call row of the calibration table). Read such a delta as 'policy hop plus "
            "connection reuse', not as policy being free.",
            "",
        ]
    return "\n".join(parts)


def section_rq2(tokens: list[dict[str, Any]], out_dir: Path) -> str:
    if not tokens:
        return "## RQ2 — Context cost\n\n_No token data in this run._\n"
    sizes = sorted({r["catalogue_size"] for r in tokens})

    def provider(r: dict[str, Any]) -> str:
        return f"{r['provider_tokens']:,}" if r.get("provider_tokens") is not None else "—"

    rows = [
        [
            r["arm"],
            SURFACES.get(r["arm"], "?"),
            str(r["catalogue_size"]),
            r["kind"],
            f"{r['bytes']:,}",
            f"{r['o200k_tokens']:,}",
            provider(r),
        ]
        for r in sorted(tokens, key=lambda r: (r["catalogue_size"], r["kind"], r["arm"]))
    ]
    model = {(SURFACES[r["arm"]], r["catalogue_size"]): r["o200k_tokens"] for r in tokens if r["kind"] == "model_tools"}
    disc = {(SURFACES[r["arm"]], r["catalogue_size"]): r["o200k_tokens"] for r in tokens if r["kind"] == "discovery"}
    groups = [f"{s} tools" for s in sizes]
    series_model = {name: [model.get((name, s), 0) for s in sizes] for name in ("native (no protocol)", "UTCP", "MCP")}
    charts.grouped_bars(
        out_dir / "rq2_model_tokens", groups, series_model, "o200k tokens", "Model-facing tool list, tokens"
    )
    series_disc = {name: [disc.get((name, s), 0) for s in sizes] for name in ("UTCP", "MCP")}
    charts.grouped_bars(
        out_dir / "rq2_discovery_tokens",
        groups,
        series_disc,
        "o200k tokens",
        "Discovery payload received by the client, tokens",
    )
    return "\n".join(
        [
            "## RQ2 — Context cost of the tool surface",
            "",
            "*Model-facing* is what an agent would actually send to a model after the arm's adapter "
            "(provider shape `{name, description, input_schema}`). *Discovery* is what the client "
            "receives from the protocol (UTCP manual / MCP `tools/list` result) and never reaches the "
            "model as is. Counted with tiktoken `o200k_base`.",
            "",
            charts.picture("rq2_model_tokens", "model-facing tool list tokens per surface and catalogue size"),
            "",
            charts.picture("rq2_discovery_tokens", "discovery payload tokens per protocol and catalogue size"),
            "",
            _table(["arm", "surface", "tools", "kind", "bytes", "o200k tokens", "provider tokens (opt-in)"], rows),
            "",
        ]
    )


def section_memory(rss: list[dict[str, Any]], foot: list[dict[str, Any]], calib: list[dict[str, Any]]) -> str:
    parts = ["## RQ1 (cont.) — Memory, cold start and HTTP client floors", ""]
    if foot:
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in foot:
            by[r["arm"]].append(r)
        rows = [
            [
                arm,
                _fmt(median(r["cold_start_ms"] for r in rs)),
                f"{median(r['client_rss_after_calls_bytes'] for r in rs) / 2**20:.1f}",
                f"{median(r['own_server_rss_bytes'] for r in rs) / 2**20:.1f}",
                str(len(rs)),
            ]
            for arm, rs in sorted(by.items())
        ]
        parts += [
            "Client side, each arm alone in a fresh process. Cold start = spawn → first successful "
            "call (includes interpreter start and imports). RQ4 proper is planned for v0.2.",
            "",
            _table(
                ["arm", "cold start ms (median)", "client RSS MiB", "own server RSS MiB (A3 stdio)", "repeats"], rows
            ),
            "",
        ]
    if rss:
        acc: dict[str, list[int]] = defaultdict(list)
        for r in rss:
            acc[r["role"]].append(r["max_bytes"])
        rows = [[role, f"{max(v) / 2**20:.1f}", f"{median(v) / 2**20:.1f}"] for role, v in sorted(acc.items())]
        parts += [
            "Server processes during measured blocks (sampled every 100 ms). `harness` hosts every "
            "arm's client and is shown for context only.",
            "",
            _table(["process", "max RSS MiB", "median of block maxima MiB"], rows),
            "",
        ]
    if calib:
        acc2: dict[str, list[int]] = defaultdict(list)
        for r in calib:
            acc2[r["client"]].append(r["latency_ns"])
        rows = []
        for client, v in acc2.items():
            s = hdr_summary(np.array(v))
            rows.append([client, _fmt(s.p50_ms), _fmt(s.p95_ms), str(s.n)])
        parts += [
            "**HTTP client floors (calibration, not arms).** The same GET to the backend through each "
            "HTTP library the arms use, concurrency 1, small payload. Differences here are client-library "
            "cost, not protocol cost.",
            "",
            _table(["client", "p50 ms", "p95 ms", "n"], rows),
            "",
        ]
    return "\n".join(parts)


def section_rq3(run_dir: Path) -> str:
    episodes = _rows(run_dir / "llm" / "episodes.parquet")
    if not episodes:
        return (
            "## RQ3 — Selection accuracy\n\n_Not run (opt-in: `make bench-llm`). v0.1 scope: 20 tasks, "
            "1 model, 3 seeds._\n"
        )
    from llm.report import rq3_markdown

    return rq3_markdown(episodes)


def section_appendix(lat: Latencies) -> str:
    rows = []
    for payload, conc in lat.cells():
        for arm in lat.arms():
            s = hdr_summary(lat.data[(arm, payload, conc)][0] * 1e6)
            rows.append(
                [payload, str(conc), arm, str(s.n), _fmt(s.p50_ms), _fmt(s.p95_ms), _fmt(s.p99_ms), _fmt(s.max_ms)]
            )
    return "\n".join(
        [
            "## Appendix — absolute latencies (HDR, ms)",
            "",
            "Hardware-dependent; quote deltas, not these.",
            "",
            _table(["payload", "c", "arm", "n", "p50", "p95", "p99", "max"], rows),
            "",
        ]
    )


def _floor_summary(calib: list[dict[str, Any]]) -> str:
    """'httpx … 1.914 ms, aiohttp keep-alive 0.752 ms' — p50 per calibration client, this run."""
    acc: dict[str, list[int]] = defaultdict(list)
    for r in calib:
        acc[r["client"]].append(r["latency_ns"])
    return ", ".join(f"{client} p50 {median(v) / 1e6:.2f} ms" for client, v in acc.items())


def threats(meta: dict[str, Any], conformance: dict[str, Any], calib: list[dict[str, Any]]) -> str:
    env = meta["environment"]
    cfg = meta["config"]
    floors = _floor_summary(calib)
    items = [
        f"Single machine: client, servers and backend share {env['cores_logical']} logical cores "
        f"({env['cpu_model']}); at concurrency {max(cfg['concurrency'])} they compete for CPU.",
        f"OS: {env['os']}; Python {env['python']}.",
        "Fake backend with near-zero server work: protocol overhead is maximally visible.",
        "Python SDKs only (utcp "
        + env["packages"].get("utcp", "?")
        + ", mcp "
        + env["packages"].get("mcp", "?")
        + ").",
        "Arms differ in HTTP client library (see the calibration table); that cost is part of each arm as shipped.",
        f"Intervals are t-intervals over {cfg['rounds']} rounds of one run"
        + (" (few rounds: wide intervals, weak evidence for small deltas)" if cfg["rounds"] < 6 else "")
        + ": they cover round-to-round drift on this machine, not differences between machines or days.",
    ]
    if meta.get("netem_impl") not in (None, "none"):
        at = (meta.get("netem") or {}).get("at", "backend")
        where = (
            "in front of the backend (tools remote, protocol servers next to the agent)"
            if at == "backend"
            else "in front of each client's first hop (protocol servers remote, next to the tools)"
        )
        handshake = (
            (
                "Every server speaks HTTPS (TLS 1.3, a test CA generated for this run), so a new connection "
                "costs one round trip for TCP and one for the TLS handshake. TLS 1.2 would cost one more."
                if cfg.get("tls")
                else "A new connection costs one round trip (plain TCP); HTTPS would add at least one more for "
                "TLS, so the cost of opening a connection per call is understated."
            )
            if meta["netem_impl"] == "builtin"
            else "This proxy delays bytes but not connection setup, so opening a connection per call is "
            "not charged at all (METHODOLOGY M7)."
        )
        items.append(
            f"Network model: `{meta['netem_impl']}` proxy {where}; latency only (no loss, no bandwidth cap). "
            + handshake
        )
    if env["os"].lower().startswith("windows"):
        items.insert(
            0,
            "**Windows run — development numbers only, do not quote.** Async HTTP client cost on Windows "
            f"differs widely by library and between runs ({floors or 'see calibration'}); A0 and every "
            "httpx hop carry that cost. Headline runs belong on a Linux VM.",
        )
        items.append(
            "Windows RSS is the working set, which the OS trims for idle processes: compare maxima, not medians."
        )
        if meta.get("netem_impl") == "builtin":
            items.append(
                "Windows asyncio timers tick at ~15.6 ms, so the built-in proxy's emulated delay comes out "
                "longer than configured; the keep-alive rows of the calibration table show the realised RTT."
            )
    if cfg["profile"] == "smoke":
        items.insert(0, "**Smoke profile**: a pipeline check with tiny samples. Not results.")
    if env["git_commit"].endswith("+dirty") or env["git_commit"] == "none":
        items.append(
            f"Code state: `{env['git_commit']}` (uncommitted changes or no git) — "
            "rerun from a clean commit before publishing."
        )
    if not conformance.get("ok"):
        items.insert(0, "**CONFORMANCE FAILED — no number in this report is valid.**")
    return "\n".join(["## Threats to validity (generated from meta.json)", "", *[f"- {i}" for i in items], ""])


def _tool_latency(cfg: dict[str, Any]) -> str:
    ms = cfg.get("tool_latency_ms") or 0.0
    jitter = cfg.get("tool_jitter_ms") or 0.0
    if not ms:
        return "none (the fake backend answers at once)"
    return f"{ms:g} ms" + (f" ± {jitter:g} ms" if jitter else "") + " per call, added by the backend"


def header(meta: dict[str, Any], conformance: dict[str, Any]) -> str:
    env, cfg = meta["environment"], meta["config"]
    concurrency = ", ".join(map(str, cfg["concurrency"]))
    ram_gib = env["ram_bytes"] / 2**30
    gate = "passed" if conformance.get("ok") else "FAILED"
    return "\n".join(
        [
            f"# toolbench-x report — `{meta['run_id']}`",
            "",
            "> Generated by `python -m report` from the parquet files in this directory. Do not edit by hand.",
            "> A reference benchmark, not a verdict on which protocol is better.",
            "",
            f"- Profile **{cfg['profile']}**; netem: `{meta.get('netem_impl', 'none')}`; "
            f"transport: {'HTTPS (TLS 1.3, per-run test CA)' if cfg.get('tls') else 'plain HTTP'}; "
            f"tool latency: {_tool_latency(cfg)}; "
            f"capture: {'on (one probe call per block, untimed)' if cfg.get('capture') else 'off'}",
            f"- Arms {', '.join(cfg['arms'])}; payloads {', '.join(cfg['payloads'])}; concurrency {concurrency}",
            f"- {cfg['measured_per_cell']} measured calls per cell over {cfg['rounds']} rounds, "
            f"{cfg['warmup']} warm-up calls per block, seed {cfg['seed']}",
            f"- Machine: {env['cpu_model']}, {env['cores_physical']} cores / {env['cores_logical']} threads, "
            f"{ram_gib:.1f} GiB RAM, {env['os']}",
            f"- Conformance gate: **{gate}** ({conformance.get('checks', 0)} checks)",
            f"- Code: `{env['git_commit']}`",
            "",
            "Planned for v0.2: arms A2 (UTCP over CLI) and A7 (Code Mode); RQ4 failure modes; catalogue size 150.",
            "",
        ]
    )


def build(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    conformance = json.loads((run_dir / "conformance.json").read_text())
    lat = Latencies(_rows(run_dir / "raw.parquet"))
    sections = [
        header(meta, conformance),
        section_rq1(lat, _rows(run_dir / "blocks.parquet"), run_dir),
        section_memory(
            _rows(run_dir / "rss.parquet"), _rows(run_dir / "footprint.parquet"), _rows(run_dir / "calibration.parquet")
        ),
        section_rq2(_rows(run_dir / "tokens.parquet"), run_dir),
        section_rq3(run_dir),
        "## RQ4 — Operations and failure modes\n\n_Planned for v0.2._ The backend already supports "
        "fault injection (timeout, 5xx, malformed body, schema drift).\n",
        section_rq5(lat, run_dir),
        threats(meta, conformance, _rows(run_dir / "calibration.parquet")),
        section_appendix(lat),
    ]
    out = run_dir / "REPORT.md"
    out.write_text("\n".join(sections), encoding="utf-8")
    return out
