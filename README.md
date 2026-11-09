# toolbench-x

A reproducible lab that exposes **the same tools** over several protocol arms — plain HTTP,
**UTCP** (Universal Tool Calling Protocol) and **MCP** (Model Context Protocol, revision
2026-07-28) — drives them with identical workloads, and reports transport overhead,
tool-surface token cost, the cost of governance, and (opt-in) tool-selection accuracy, all with
confidence intervals.

## What this is, and what it is not

- **It is** a reference benchmark: deltas on stated hardware, for a stated workload, at pinned
  library versions, with every raw measurement committed next to the report generated from it.
- **It is not** a verdict on which protocol is "better". A protocol is more than its per-call
  overhead, and this lab measures one machine, one fake backend and the Python SDKs only.

What the numbers **can** support: overhead deltas over a raw HTTP call on the stated machine;
the token cost of each tool surface; accuracy differences with CIs on the stated golden set; the
cost of adding policy + audit to each protocol. What they **cannot** support: "X% faster in
production", anything about scale beyond one machine, or accuracy on tasks unlike the golden set.

## Research questions (v0.1)

| | Question | Status |
|---|---|---|
| RQ1 | Latency / throughput / memory each arm adds over a raw HTTP call | ✅ |
| RQ2 | Tokens each arm's tool surface puts in the model's context (10 and 40 tools) | ✅ |
| RQ3 | Does the protocol surface change tool-selection accuracy? | ✅ opt-in mini run (20 tasks, 1 model, 3 seeds) |
| RQ4 | Cold start, RSS, behaviour under backend failure | v0.2 (fault injection already in the backend) |
| RQ5 | What does it cost to give UTCP the policy + audit layer a gateway gives MCP? | ✅ |

## Arms

| Arm | Path | |
|---|---|---|
| A0 | client → backend (`httpx`) | baseline |
| A1 | UTCP client → backend (HTTP call templates, manual at `/utcp`) | |
| A3 | MCP client → stdio MCP server → backend | |
| A4 | MCP client → Streamable HTTP MCP server (stateless) → backend | |
| A5 | MCP client → gateway (policy + audit) → A4's server → backend | governance |
| A6 | UTCP client → policy sidecar (policy + audit) → backend | governance |
| A1p | A1 with one pooled HTTP session instead of one per call | sensitivity only |
| A4j | A4 with the MCP server set to `json_response=True` | sensitivity only |
| A2, A7 | UTCP over CLI; Code Mode | planned v0.2 |

[ARMS.md](ARMS.md) gives the exact configuration of each arm. It is written so UTCP and MCP
maintainers can check that their protocol is represented fairly — issues welcome.

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and Python ≥ 3.12.

```bash
make install
```

```bash
make test
```

```bash
make bench PROFILE=local
```

`make install` needs the network once (packages plus the o200k tokenizer). After that,
`make test` and `make bench` use nothing beyond localhost and need no API keys. No `make`?
Each target is a single `uv run ...` line in the [Makefile](Makefile).

| Command | What it does |
|---|---|
| `make bench PROFILE=local` | full run on loopback: conformance gate → interleaved blocks → footprint → tokens → report |
| `make bench PROFILE=netem` | the same with 20 ms ± 5 ms RTT between protocol layer and backend |
| `make smoke` | ~2-minute pipeline check (what CI runs); never reported as results |
| `make bench-llm` | RQ3 against a live model (needs Anthropic credentials, costs money) |
| `make replay` | RQ3 scoring on the committed **synthetic** fixtures, offline |
| `make report RUN=results/<run_id>` | regenerate `REPORT.md` and charts from that run's parquet files |

Each run writes `results/<run_id>/`: `raw.parquet` (every call), `blocks.parquet`,
`rss.parquet`, `footprint.parquet`, `tokens.parquet`, `calibration.parquet`, `meta.json`
(versions, hardware, config, seeds, realised block order), `conformance.json`, `REPORT.md` and
SVG charts. Reports are generated from the parquet files only and never edited by hand.

## How to reproduce publishable numbers

1. **Use a clean Linux VM**, not a laptop (the reference setup is a GCP `e2-standard-4`, Ubuntu
   24.04). State the machine; `meta.json` records it anyway. Keep the checkout clean: put any
   helper scripts and logs outside the repo, or the run is stamped `+dirty`.
2. Run `make bench PROFILE=local`, then `make bench PROFILE=netem`.
3. Read the **HTTP client floors** table before attributing any delta to a protocol: arms differ
   in HTTP library as shipped (utcp-http uses aiohttp with a new session per call, the MCP SDK
   uses httpx2, A0 uses httpx).
4. Optionally `make bench-llm` for RQ3, and `python -m llm.run --out results/<run_id>/llm`
   followed by `make report RUN=results/<run_id>` to fold it into that run's report.

## Committed reference runs

| Run | Machine | Profile | Use |
|---|---|---|---|
| [`20261108T231003Z-local-b56aa9`](results/reference/20261108T231003Z-local-b56aa9/REPORT.md) | GCP e2-standard-4 (4 vCPU Intel Xeon @ 2.20 GHz, 16 GB), Ubuntu 24.04 | local | **headline** |
| [`20261108T232129Z-netem-b56aa9`](results/reference/20261108T232129Z-netem-b56aa9/REPORT.md) | same VM | netem (20 ms ± 5 ms RTT) | **headline** |
| [`20261107T160451Z-local-5bb9e5`](results/reference/20261107T160451Z-local-5bb9e5/REPORT.md) | Windows 11 laptop | local | development only — do not quote |

Both headline runs come from commit `c6e269f` (recorded in their `meta.json` as `9ca078b`, its
hash before a message-only history rewrite; see [COMMIT_MAP.md](results/reference/COMMIT_MAP.md))
with a clean working tree, 108,054 measured calls
each, and passed the conformance gate. The netem run has one failed call (A5, small payload,
concurrency 32): the MCP server's pooled httpx connection to the backend was dropped through the
latency proxy. That hop is written by the lab, not by either protocol; it is listed in the errors
column and METHODOLOGY's known threats.

The headline local run also carries the **RQ3 mini-run** (`claude-opus-5-5`, 20 tasks × 3
repeats × 3 tool surfaces, 180 episodes, $11.31). Strict accuracy was 86.7% (native), 85.0%
(UTCP) and 88.3% (MCP), with overlapping CIs: no measurable difference. Every failure was an
extra call after the right first call (search refinements and a repeated count, caused by the
fake backend's unrealistic responses; METHODOLOGY threat 9). UTCP's namespaced tool names cost
about 600 more input tokens per episode (~4%).

### Sensitivity: is UTCP's network cost the protocol or the plugin?

Two more runs on a fresh e2-standard-4 (commit `e52d716`, arms A0, A1, A1p, A4, 72,036 calls
each, 0 errors) answer it. Across the 20 ms network, one call at a time, small payload:

| Arm | Δp50 over A0 [95% CI] |
|---|---|
| A1, stock UTCP (new connection per call) | +21.78 ms [+21.47, +22.08] |
| A1p, UTCP with one pooled connection | −0.41 ms [−0.96, −0.15] |
| A4, MCP over HTTP | +4.83 ms [+4.51, +5.05] |

Pooling removes UTCP's whole network penalty in every payload and concurrency cell; A1p sits
at or just below A0 because aiohttp with a reused connection is slightly faster than A0's httpx
(see the calibration table). The extra round trip belongs to the `utcp-http` plugin, not to the
UTCP protocol. The same runs also reproduce the headline numbers on a different VM (A1 +21.78 vs
+21.40 ms, A4 +4.83 vs +4.56 ms). Reports:
[local](results/sensitivity/20261109T004545Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261109T005146Z-netem-b56aa9/REPORT.md).

### Sensitivity: does SSE framing cost MCP anything?

In `mcp` 2.3.0's 2026-07-28 mode the default server already answers fast calls with plain JSON;
SSE is only used if a handler emits a notification or runs past 15 s (ARMS.md, A4j). Arm A4j turns
on `json_response=True`, which skips that deferral machinery. Commit `70b7b16`, 54,027 calls per
run, 0 errors:

| Δp50 over A0 | A4 (default) | A4j (`json_response=True`) |
|---|---|---|
| same machine, c=1, small | +4.99 ms [+4.97, +5.02] | +4.66 ms [+4.63, +4.69] |
| 20 ms network, c=1, small | +5.13 ms [+4.68, +5.28] | +4.82 ms [+4.36, +5.00] |
| 20 ms network, c=8, small | +10.78 ms [+10.55, +11.07] | +9.23 ms [+8.92, +9.54] |

JSON mode trims about 0.3 ms per call at concurrency 1 and up to ~1.5 ms at concurrency 8; it does
not change the comparison. Reports: [local](results/sensitivity/20261109T022949Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261109T023636Z-netem-b56aa9/REPORT.md).

### Sensitivity: would Toxiproxy have shown the UTCP penalty?

No. The same arms with `NETEM_IMPL=toxiproxy` (Toxiproxy 2.13.0, 10 ms ± 2 ms each way):

| Across the simulated network | built-in proxy | Toxiproxy |
|---|---|---|
| A1, stock UTCP, Δp50 over A0 (c=1, small) | +21.78 ms | +0.56 ms [+0.49, +0.64] |
| calibration: aiohttp, new session per call | 46.0 ms | 22.8 ms |
| calibration: aiohttp, reused connection | 23.7 ms | 21.7 ms |

Toxiproxy completes the client's TCP handshake locally and delays only the bytes, so a new
connection per call costs almost nothing extra and UTCP's network penalty disappears from the
measurement. That is why the lab's default network model is its own proxy, which charges one round
trip per new connection (METHODOLOGY M7). Report:
[toxiproxy](results/sensitivity/20261109T025540Z-netem-b56aa9/REPORT.md).

On the Windows laptop the cost of an async loopback call varied a lot by HTTP library and
between sessions (httpx p50 ~1.9–5.5 ms, aiohttp keep-alive ~0.7 ms), which moves A0 and every
httpx hop; its report says so with that run's own calibration numbers.

## Related work

- [mohamedazaddou/mcp-utcp-bench](https://github.com/mohamedazaddou/mcp-utcp-bench) (November
  2026): ten tools on one machine; MCP over stdio about 2.6–3.5 ms per call against 1.0–1.3 ms for
  UTCP; discovery and context cost; independently found that the HTTP client library can distort
  the comparison. Single machine, so it does not show the network effect measured here.
- [NiharDaily, "MCP vs UTCP: we timed both on the same 10 tools"](https://www.nihardaily.com/posts/mcp-vs-utcp-we-timed-both-on-the-same-10-tools):
  single-machine timings (UTCP 0.161 ms, plain HTTP 0.162 ms, MCP 0.632 ms).
- [Stacklok, "MCP server performance: transport protocol matters"](https://stacklok.com/blog/mcp-server-performance-transport-protocol-matters/):
  MCP Streamable HTTP with shared sessions reached about 10× the throughput of a new session per
  request, the same lesson as A1 vs A1p on the UTCP side.
- [TM Dev Lab, MCP server benchmark v2](https://www.tmdevlab.com/mcp-server-performance-benchmark-v2.html):
  an SDK that always answered stateless calls with SSE paid a fixed ~40 ms on some tools; JSON
  responses removed it. Sensitivity arm A4j checks the equivalent setting in the Python SDK.
- [Edoardo Dusi, "Is stateless MCP just REST?"](https://dev.to/aws/is-stateless-mcp-just-rest-i-ran-180-tests-to-find-out-5dib):
  stateless MCP (2026-07-28) against REST with one model; token differences track description
  density rather than protocol.

Our single-machine results agree with the first two. What this lab adds is the network profile
(and the cause of UTCP's extra round trip), a like-for-like cost of governance on both protocols,
tool choice through UTCP and MCP surfaces, and the method: a byte-identical conformance gate,
confidence intervals, shuffled rounds and a replication on a second VM.

## Methodology in one paragraph

Dependencies are pinned to versions at least 14 days old (enforced for transitive deps with
uv's `exclude-newer`). Every run first proves all arms return byte-identical results
(conformance gate), then runs each arm × payload × concurrency cell in an order reshuffled
every round, discards warm-up calls, records every call, and reports p50/p95 deltas over A0
with 95% bootstrap CIs stratified by round. Overlapping CIs are reported as "no measurable
difference" — never ranked. Full rules: [METHODOLOGY.md](METHODOLOGY.md). Design and every
decision taken: [SPEC.md](SPEC.md). Contributor rules: [CONTRIBUTING.md](CONTRIBUTING.md).

## Layout

```
backend/   FastAPI fake backend, catalogue, tool generator, payload sizing, faults
arms/      one module per arm, MCP server, model-facing adapters
policy/    policy.yaml, decision engine, audit log, gateway (A5), sidecar (A6)
harness/   lab processes, conformance, runner, stats, RSS, footprint, tokens, netem, calibration
llm/       provider interface, golden set, agent loop, scorer, replay
report/    REPORT.md + SVG charts from parquet
results/   gitignored except the reference run
tests/     offline tests (localhost only)
```

## Licence

[Apache-2.0](LICENSE), except [`arms/utcp_pooled_protocol.py`](arms/utcp_pooled_protocol.py),
which is derived from utcp-http and stays under its original MPL-2.0 licence (see
[NOTICE](NOTICE)).
