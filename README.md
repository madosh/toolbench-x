# toolbench-x

[![ci](https://github.com/madosh/toolbench-x/actions/workflows/ci.yml/badge.svg)](https://github.com/madosh/toolbench-x/actions/workflows/ci.yml)
[![licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)

A reproducible lab that exposes **the same tools** over several protocol arms — plain HTTP,
**UTCP** (Universal Tool Calling Protocol) and **MCP** (Model Context Protocol, revision
2026-07-28) — drives them with identical workloads, and reports transport overhead,
tool-surface token cost, the cost of governance, and (opt-in) tool-selection accuracy, all with
confidence intervals.

**Article:** [UTCP vs MCP, measured](https://medium.com/@mahmoudelaskare/utcp-vs-mcp-measured-3a9f191f5ddb), the story behind
these numbers.

![The test environment: each protocol's client takes its own path to the same tool API, across a simulated or real network](assets/test-environment.png)

## Key findings

Extra latency per tool call over a plain HTTP call, p50, one call at a time, small payload, Python
SDKs (`utcp 1.2.0` / `utcp-http 1.1.14`, `mcp 2.3.0`), GCP e2-standard-4 VMs, 10 rounds per run.

1. **On one machine, UTCP's direct-call model holds.** Stock UTCP cannot be told apart from plain
   HTTP (+0.00 ms); MCP adds 2.5 ms (stdio) to 4.4 ms (Streamable HTTP).
   [Headline runs](RESULTS.md#headline-runs)
2. **Across a network the picture flips.** With the tools 20 ms away, stock UTCP adds **+21.6 ms**
   per call, one extra round trip; over HTTPS **+47 ms**, two (TCP, then TLS). MCP over HTTP stays
   at about +5 ms in every setting. [HTTPS](RESULTS.md#https-and-a-tool-that-takes-20-ms)
3. **In the most production-like setting measured** (HTTPS, 20 ms network, a tool that takes
   about 20 ms) stock UTCP **doubles** the time of a tool call (+102%); MCP adds 12%, MCP behind a
   policy gateway 18%.
4. **A real network agrees, and a gateway in front of the tools does not help.** With the tool side
   on a second VM in another region (HTTPS), stock UTCP adds **+17.6 ms** per call with the tools
   7.6 ms away (+177% of a plain call) and **+201 ms** with them 106 ms away (+197%): two round trips
   per call. MCP adds about 5 ms at both distances. An nginx gateway changes neither: the client
   still opens a new connection to it for every call.
   [Real network](RESULTS.md#across-a-real-network-with-and-without-an-nginx-gateway)
5. **It is the plugin, not the protocol.** The Python `utcp-http` plugin opens a new HTTP session,
   so a new connection, for every call. The same client with one pooled session is as fast as
   plain HTTP in every setting measured (−0.4 to −0.7 ms). A fix is offered upstream.
   [The protocol or the plugin?](RESULTS.md#is-it-the-protocol-or-the-plugin)
6. **Which MCP matters.** MCP's flat network cost holds for revision 2026-07-28. On the previous
   era (2025-11-25) the same SDK's client opens a connection per call too: +26 ms with the server
   20 ms away. Servers written with the high-level `MCPServer` cost the same for small results,
   about 10 ms more per call at 100 KB, and put 20% more tokens in the model's tool list.
   [Previous era](RESULTS.md#the-previous-mcp-protocol-era-a4l),
   [`MCPServer`](RESULTS.md#the-high-level-mcpserver-api-a4h)
7. **Governance costs about the same on both.** A policy and audit hop adds about 2.3 ms whether
   it is an MCP gateway or a UTCP sidecar. [Governance](RESULTS.md#governance)

Every number comes with its interval, raw data and report in [`results/`](results/README.md), and
can be reproduced with one command per profile. **[RESULTS.md](RESULTS.md)** has every setting in
detail.

## Results at a glance

Extra latency over plain HTTP (A0), p50, ms. Each column is its own run, compared with its own A0;
intervals and reports are in [RESULTS.md](RESULTS.md).

| Arm | Same machine, HTTP | 20 ms simulated, HTTP | 20 ms simulated, HTTPS | Real network, 7.6 ms, HTTPS | Real network, 106 ms, HTTPS |
|---|---|---|---|---|---|
| A1, UTCP (stock) | +0.00 | +21.60 | **+47.35** | **+17.58** | **+201.48** |
| A1p, UTCP (pooled session) | −0.69 | −0.45 | −0.39 | −0.62 | −0.56 |
| A3, MCP stdio | +2.55 | +3.00 | +2.90 | +2.72 | +3.34 |
| A4, MCP Streamable HTTP | +4.39 | +4.95 | +5.34 | +5.04 | +5.00 |
| A5, MCP + policy gateway | +6.79 | +7.37 | +8.01 | +7.90 | +8.13 |
| A6, UTCP + policy sidecar | +2.24 | +23.89 | **+48.99** | **+20.33** | **+204.49** |
| A0's own p50 | 1.7 | 25.0 | 25.3 | 9.9 | 102.1 |

"20 ms simulated" puts the delay in front of each client's first hop (`netem-remote`). On the
real network, nginx in front of the tools (A1n, A4n) changes UTCP and MCP by less than half a
millisecond.

## What this is, and what it is not

- **It is** a reference benchmark: deltas on stated hardware, for a stated workload, at pinned
  library versions, with every raw measurement committed next to the report generated from it.
- **It is not** a verdict on which protocol is "better". A protocol is more than its per-call
  overhead, and this lab measures one machine (or two, across a real network), one fake backend
  and the Python SDKs only. MCP is measured on its current revision, 2026-07-28; the previous era
  is a sensitivity arm (A4l).

What the numbers **can** support: overhead deltas over a raw HTTP call on the stated machine;
the token cost of each tool surface; accuracy differences with CIs on the stated golden set; the
cost of adding policy + audit to each protocol. What they **cannot** support: "X% faster in
production", anything about scale beyond one client machine, or accuracy on tasks unlike the
golden set.

## Research questions

| | Question | Status |
|---|---|---|
| RQ1 | Latency / throughput / memory each arm adds over a raw HTTP call | ✅ |
| RQ2 | Tokens each arm's tool surface puts in the model's context (10 and 40 tools) | ✅ |
| RQ3 | Does the protocol surface change tool-selection accuracy? | ✅ opt-in mini run (20 tasks, 1 model, 3 seeds): a sanity check, too small to compare surfaces ([details](RESULTS.md#rq3-mini-run)) |
| RQ4 | Cold start, RSS, behaviour under backend failure | Partly: cold start and RSS are in every report; behaviour under backend failure is planned (fault injection is already in the backend) |
| RQ5 | What does it cost to give UTCP the policy + audit layer a gateway gives MCP? | ✅ |

## Arms

Every arm ends at the same fake backend and must return byte-identical results before anything
is timed.

```mermaid
flowchart LR
    subgraph agent["Harness: the agent's side"]
        c0["A0: httpx"]
        c1["A1: UTCP client"]
        c6["A6: UTCP client"]
        c3["A3: MCP client"]
        c4["A4: MCP client"]
        c5["A5: MCP client"]
    end
    sc["Sidecar<br/>policy + audit"]
    s3["MCP server<br/>stdio child process"]
    s4["MCP server<br/>Streamable HTTP, stateless"]
    gw["Gateway<br/>policy + audit"]
    be[("Fake backend<br/>one tool catalogue")]

    c0 -->|"HTTP"| be
    c1 -->|"HTTP call template"| be
    c6 -->|"HTTP call template"| sc -->|"HTTP"| be
    c3 -->|"stdio"| s3 -->|"HTTP"| be
    c4 -->|"JSON-RPC over HTTP"| s4 -->|"HTTP"| be
    c5 -->|"JSON-RPC over HTTP"| gw -->|"HTTP"| s4
```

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
| A4h | A4 with the MCP server written with the SDK's high-level `MCPServer` | sensitivity only |
| A4l | A4 on the previous protocol era (2025-11-25): `initialize` handshake, stateful session, SSE | sensitivity only |
| A1n, A4n | A1 and A4 through an nginx reverse proxy (keep-alive upstreams), as most APIs are deployed | sensitivity only |
| A2, A7 | UTCP over CLI; Code Mode | planned |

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
| `make bench PROFILE=netem` | the same with 20 ms ± 5 ms RTT in front of the backend |
| `make bench PROFILE=netem-remote` | the same delay in front of each client's first hop (remote protocol servers) |
| `uv run python -m harness.bench --profile <p> --tls` | any profile over HTTPS: every lab server uses TLS 1.3 with a per-run test CA |
| `uv run python -m harness.bench --profile <p> --tool-latency-ms 20` | any profile with each tool call taking 20 ms inside the backend, like a slower real API |
| `make smoke` | ~2-minute pipeline check (what CI runs); never reported as results |
| `make bench-llm` | RQ3 against a live model (needs Anthropic credentials, costs money) |
| `make replay` | RQ3 scoring on the committed **synthetic** fixtures, offline |
| `make report RUN=results/<run_id>` | regenerate `REPORT.md` and charts from that run's parquet files |

What one run does:

```mermaid
flowchart LR
    up["Start the lab<br/>backend, MCP server,<br/>gateway, sidecar"] --> gate{"Conformance gate<br/>every arm × 9 tools × 3 payloads<br/>byte-identical?"}
    gate -- "any byte differs" --> abort["Abort<br/>nothing is measured"]
    gate -- "pass" --> blocks["10 rounds × 54 cells<br/>order reshuffled every round<br/>200 warm-up + 200 timed calls"]
    blocks --> side["Side measurements<br/>RSS, cold start,<br/>HTTP client floors, tokens"]
    side --> raw[("parquet files<br/>every call")]
    raw --> report["REPORT.md + charts<br/>generated, never hand-edited"]
```

Each run writes `results/<run_id>/`: `raw.parquet` (every call), the block, memory, footprint,
token and calibration tables, `meta.json` (versions, hardware, machine id hash, config, seeds,
realised block order), `conformance.json`, `REPORT.md` and SVG charts.

The only secret the lab ever uses is the Anthropic key for the opt-in RQ3 run. Keep it out of
the repo: copy [`.env.example`](.env.example) to `.env` (git-ignored) and run
`uv run --env-file .env python -m llm.run`, or export `ANTHROPIC_API_KEY` in your shell.

## Watching a run live

Every run writes `live.jsonl` to its folder as it goes, and by default captures one untimed probe
call per block at every lab server on that arm's path. A small dashboard turns both into a live
page:

```bash
uv run python -m dashboard            # serves http://127.0.0.1:8790, follows the newest run in results/
uv run python -m harness.bench --profile local
```

It shows the run's phase and ETA, each arm's running extra latency, and a call inspector: every
hop a sample call took (for A5: client → MCP gateway → MCP server → backend) with headers,
JSON-RPC bodies, SSE frames, sizes, server time, and whether the connection was new or reused.
On a VM it listens on loopback only; open it through an SSH tunnel:
`ssh -L 8790:127.0.0.1:8790 <vm>`, then `http://localhost:8790`. Finished runs replay from their
`live.jsonl`.

Capture happens before each block's warm-up and never touches a timed call; `--no-capture` turns
it off. A back-to-back check found no effect on the numbers
([details](RESULTS.md#does-live-capture-change-the-numbers)).

## How to reproduce publishable numbers

1. **Use a clean Linux VM**, not a laptop (the reference setup is a GCP `e2-standard-4`, Ubuntu
   24.04). State the machine; `meta.json` records it anyway. Keep the checkout clean: put any
   helper scripts and logs outside the repo, or the run is stamped `+dirty`.
2. Run `make bench PROFILE=local`, then `PROFILE=netem` and `PROFILE=netem-remote`. To include
   the sensitivity arms in the same interleaved run, add them explicitly:
   `uv run python -m harness.bench --profile netem --arms A0,A1,A1p,A3,A4,A4j,A4h,A4l,A5,A6`.
3. For a real network, use two VMs in different regions (same VPC, internal addresses, `nginx`
   installed on both for A1n/A4n). On the tool VM:
   `uv run python -m harness.toolside --public-host <its internal IP> --manifest toolside.json --tls`.
   Copy `toolside.json` to the agent VM and run
   `uv run python -m harness.bench --profile local --remote-tools toolside.json --tls --arms A0,A1,A1p,A3,A4,A5,A6,A1n,A4n --payloads small --concurrency 1`.
   Use `--tls`: `utcp-http` refuses plain HTTP to anything but loopback.
4. Read the **HTTP client floors** table before attributing any delta to a protocol: arms differ
   in HTTP library as shipped (utcp-http uses aiohttp with a new session per call, the MCP SDK
   uses httpx2, A0 uses httpx).
5. Do not compare numbers across runs as if they shared an interval. An interval covers
   round-to-round drift inside one run; put the arms you want to compare in the same run.
6. Optionally `make bench-llm` for RQ3, and `python -m llm.run --out results/<run_id>/llm`
   followed by `make report RUN=results/<run_id>` to fold it into that run's report.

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

Our single-machine results agree with the first two. What this lab adds is the network effect,
measured on a simulated network and on a real one (with and without an nginx gateway), and its
cause in UTCP's Python plugin; a like-for-like cost of governance on both protocols; tool choice
through UTCP and MCP surfaces; and the method: a byte-identical conformance gate, confidence
intervals over rounds, shuffled rounds and a replication on a second VM.

## Methodology in one paragraph

Dependencies are pinned to versions at least 14 days old (enforced for transitive deps with
uv's `exclude-newer`). Every run first proves all arms return byte-identical results
(conformance gate), then runs each arm × payload × concurrency cell in an order reshuffled
every round, discards warm-up calls, records every call, and reports p50/p95 deltas over A0
averaged over rounds, with 95% t-intervals over the per-round deltas. Overlapping CIs are
reported as "no measurable difference" — never ranked. Full rules:
[METHODOLOGY.md](METHODOLOGY.md). Design and every decision taken: [SPEC.md](SPEC.md).
Contributor rules: [CONTRIBUTING.md](CONTRIBUTING.md).

## Layout

```
backend/    FastAPI fake backend, catalogue, tool generator, payload sizing, faults
arms/       one module per arm, MCP server, model-facing adapters
policy/     policy.yaml, decision engine, audit log, gateway (A5), sidecar (A6)
harness/    lab processes, conformance, runner, stats, RSS, footprint, tokens, netem, calibration,
            nginx (A1n/A4n), toolside (the tool side on its own machine, for real-network runs)
dashboard/  live dashboard for a running or finished run
llm/        provider interface, golden set, agent loop, scorer, replay
report/     REPORT.md + SVG charts from parquet
results/    gitignored except the committed reference and sensitivity runs
assets/     images used by this README
tests/      offline tests (localhost only)
```

## Licence

[Apache-2.0](LICENSE), except [`arms/utcp_pooled_protocol.py`](arms/utcp_pooled_protocol.py),
which is derived from utcp-http and stays under its original MPL-2.0 licence (see
[NOTICE](NOTICE)).
