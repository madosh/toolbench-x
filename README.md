# toolbench-x

[![ci](https://github.com/madosh/toolbench-x/actions/workflows/ci.yml/badge.svg)](https://github.com/madosh/toolbench-x/actions/workflows/ci.yml)
[![licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)

A reproducible lab that exposes **the same tools** over several protocol arms — plain HTTP,
**UTCP** (Universal Tool Calling Protocol) and **MCP** (Model Context Protocol, revision
2026-07-28) — drives them with identical workloads, and reports transport overhead,
tool-surface token cost, the cost of governance, and (opt-in) tool-selection accuracy, all with
confidence intervals.

![The test environment: each protocol's client takes its own path to the same tool API, across a simulated or real network](assets/test-environment.png)

## Key findings

Extra latency per tool call over a plain HTTP call, p50, one call at a time, small payload, Python
SDKs (`utcp 1.2.0` / `utcp-http 1.1.14`, `mcp 2.3.0`), GCP e2-standard-4 VMs, 10 rounds per run.

1. **On one machine, UTCP's direct-call model holds.** Stock UTCP cannot be told apart from plain
   HTTP (+0.00 ms); MCP adds 2.5 ms (stdio) to 4.4 ms (Streamable HTTP).
   [Results so far](#results-so-far)
2. **Across a network the picture flips.** With the tools 20 ms away, stock UTCP adds **+21.6 ms**
   per call, one extra round trip; over HTTPS **+47 ms**, two (TCP, then TLS). MCP over HTTP stays
   at about +5 ms in every setting. [HTTPS](#sensitivity-https-and-a-tool-that-takes-20-ms)
3. **In the most production-like setting measured** (HTTPS, 20 ms network, a tool that takes
   about 20 ms) stock UTCP **doubles** the time of a tool call (+102%); MCP adds 12%, MCP behind a
   policy gateway 18%.
4. **A real network agrees, and a gateway in front of the tools does not help.** With the tool side
   on a second VM in another region (HTTPS), stock UTCP adds **+17.6 ms** per call with the tools
   7.6 ms away (+177% of a plain call) and **+201 ms** with them 106 ms away (+197%): two round trips
   per call. MCP adds about 5 ms at both distances. An nginx gateway changes neither: the client
   still opens a new connection to it for every call.
   [Real network](#across-a-real-network-with-and-without-an-nginx-gateway)
5. **It is the plugin, not the protocol.** The Python `utcp-http` plugin opens a new HTTP session,
   so a new connection, for every call. The same client with one pooled session is as fast as
   plain HTTP in every setting measured (−0.4 to −0.7 ms). A fix is offered upstream.
   [The plugin or the protocol?](#sensitivity-is-utcps-network-cost-the-protocol-or-the-plugin)
6. **Which MCP matters.** MCP's flat network cost holds for revision 2026-07-28. On the previous
   era (2025-11-25) the same SDK's client opens a connection per call too: +26 ms with the server
   20 ms away. Servers written with the high-level `MCPServer` cost the same for small results,
   about 10 ms more per call at 100 KB, and put 20% more tokens in the model's tool list.
   [Previous era](#sensitivity-the-previous-mcp-protocol-era-a4l),
   [`MCPServer`](#sensitivity-the-high-level-mcpserver-api-a4h)
7. **Governance costs about the same on both.** A policy and audit hop adds about 2.3 ms whether
   it is an MCP gateway or a UTCP sidecar. [Results so far](#results-so-far)

Every number comes with its interval, raw data and report in [`results/`](results/README.md), and
can be reproduced with one command per profile. Runs can be watched live
([dashboard](#watching-a-run-live)).

## What this is, and what it is not

- **It is** a reference benchmark: deltas on stated hardware, for a stated workload, at pinned
  library versions, with every raw measurement committed next to the report generated from it.
- **It is not** a verdict on which protocol is "better". A protocol is more than its per-call
  overhead, and this lab measures one machine (or two, across a real network), one fake backend
  and the Python SDKs only. MCP is
  measured on its current revision, 2026-07-28; the previous era is a sensitivity arm (A4l).

What the numbers **can** support: overhead deltas over a raw HTTP call on the stated machine;
the token cost of each tool surface; accuracy differences with CIs on the stated golden set; the
cost of adding policy + audit to each protocol. What they **cannot** support: "X% faster in
production", anything about scale beyond one client machine, or accuracy on tasks unlike the
golden set.

## Research questions (v0.1)

| | Question | Status |
|---|---|---|
| RQ1 | Latency / throughput / memory each arm adds over a raw HTTP call | ✅ |
| RQ2 | Tokens each arm's tool surface puts in the model's context (10 and 40 tools) | ✅ |
| RQ3 | Does the protocol surface change tool-selection accuracy? | ✅ opt-in mini run (20 tasks, 1 model, 3 seeds): a sanity check, too small to compare surfaces |
| RQ4 | Cold start, RSS, behaviour under backend failure | v0.2 (fault injection already in the backend) |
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
| A2, A7 | UTCP over CLI; Code Mode | planned v0.2 |

[ARMS.md](ARMS.md) gives the exact configuration of each arm. It is written so UTCP and MCP
maintainers can check that their protocol is represented fairly — issues welcome.

## Where the simulated network sits

The two network profiles add the same 20 ms ± 5 ms round trip, and every arm crosses it exactly
once. They differ in which hop crosses it, and so in whose code is being tested over a network.
Dotted arrows cross the simulated network; solid arrows stay on loopback.

```mermaid
flowchart TB
    subgraph p1["netem"]
        direction LR
        u1["UTCP client"] -. "20 ms" .-> b1[("backend")]
        m1["MCP client"] --> ms1["MCP server<br/>next to the agent"] -. "20 ms" .-> b1
    end
    subgraph p2["netem-remote"]
        direction LR
        u2["UTCP client"] -. "20 ms" .-> b2[("backend")]
        m2["MCP client"] -. "20 ms" .-> ms2["MCP server<br/>next to the tools"] --> b2
    end
    p1 ~~~ p2
```

`PROFILE=netem` models remote tools with the protocol servers running next to the agent;
`PROFILE=netem-remote` models remote protocol servers running next to the tools.
In `netem` the MCP arms' network hop is the lab-written server's pooled connection to the
backend, not the MCP SDK's client. `netem-remote` puts the MCP SDK client on the network hop.
The headline runs cover both placements, so claims about MCP and UTCP clients over a network
come from `netem-remote`, where each protocol's own client makes the network hop.

Independent of any timing, a test counts the TCP connections each client opens per call
([tests/test_connections_per_call.py](tests/test_connections_per_call.py)). Stock UTCP (A1, A6)
opens a new one for every call; plain httpx (A0), pooled UTCP (A1p) and the MCP SDK client (A4,
A5) reuse theirs. A new connection costs a round trip, so that count is the structural reason
behind the network result.

## Results so far

Headline runs: three profiles on one GCP `e2-standard-4` (Ubuntu 24.04), one clean commit,
`utcp 1.2.0`, `utcp-http 1.1.14`, `mcp 2.3.0`, 8 arms, 10 rounds, 144,000 calls per run, conformance
gate passed (216 checks). Extra latency over plain HTTP (A0), p50, one call at a time, small
payload, 95% intervals over rounds:

| Arm | Same machine | 20 ms network in front of the backend (`netem`) | 20 ms network in front of the protocol servers (`netem-remote`) |
|---|---|---|---|
| A1, UTCP (stock) | +0.00 ms [−0.28, +0.29] | +21.83 ms [+21.55, +22.12] | +21.60 ms [+21.38, +21.82] |
| A1p, UTCP (pooled connection) | −0.69 ms [−0.97, −0.41] | −0.37 ms [−0.75, +0.00] | −0.45 ms [−0.79, −0.12] |
| A3, MCP stdio | +2.55 ms [+2.24, +2.87] | +3.19 ms [+2.96, +3.42] | +3.00 ms [+2.80, +3.21] |
| A4, MCP HTTP | +4.39 ms [+3.98, +4.79] | +4.70 ms [+4.43, +4.97] | +4.95 ms [+4.78, +5.13] |
| A4j, MCP HTTP, JSON responses | +4.06 ms [+3.58, +4.54] | +4.49 ms [+4.21, +4.77] | +4.70 ms [+4.47, +4.93] |
| A5, MCP + gateway | +6.79 ms [+6.34, +7.25] | +7.23 ms [+6.93, +7.52] | +7.37 ms [+7.05, +7.68] |
| A6, UTCP + sidecar | +2.24 ms [+1.95, +2.53] | +2.58 ms [+2.37, +2.78] | +23.89 ms [+23.60, +24.17] |

- **On one machine** stock UTCP cannot be told apart from plain HTTP. MCP adds about 2.5 ms
  (stdio) to 4.4 ms (HTTP) per call.
- **Across a network** stock UTCP pays one extra round trip per call, about +21.6 to +21.8 ms in
  both placements, because the `utcp-http` plugin opens a new connection for every call. The MCP
  SDK client does not: with the MCP server remote, MCP HTTP is +4.95 ms, within about half a millisecond of its same-machine +4.39 ms.
  In `netem-remote` the UTCP sidecar (A6) is remote too, so the UTCP client pays the same extra
  round trip to reach it.
- **Pooling removes UTCP's penalty.** With one pooled connection (A1p) UTCP is at or just below
  plain HTTP in every placement, because aiohttp on a reused connection is slightly faster than
  A0's httpx (see the calibration table in each report). The extra round trip belongs to the
  `utcp-http` plugin, not to the UTCP protocol.

```mermaid
sequenceDiagram
    participant C as Client
    participant B as Backend, 20 ms away
    Note over C,B: Reused connection, 1 round trip, about 23 ms
    C->>B: request
    B-->>C: response
    Note over C,B: New connection per call, 2 round trips, about 46 ms
    C->>B: TCP SYN
    B-->>C: SYN-ACK
    C->>B: request
    B-->>C: response
```

- **Governance** (policy + audit), cost added by the policy hop, A6 − A1 for UTCP and A5 − A4 for
  MCP, p50, small payload, one call at a time:

  | | UTCP + sidecar | MCP + gateway | Reading |
  |---|---|---|---|
  | same machine | +2.24 ms [+2.18, +2.29] | +2.41 ms [+2.00, +2.82] | no measurable difference |
  | `netem` | −19.26 ms [−19.54, −18.97] | +2.53 ms [+2.35, +2.70] | UTCP sidecar "cheaper" |
  | `netem-remote` | +2.29 ms [+1.95, +2.63] | +2.41 ms [+2.15, +2.67] | no measurable difference |

  When the policy hop is on the same side of the network for both protocols (same machine, or
  `netem-remote`), it costs about 2.2 to 2.4 ms either way. The −19 ms in `netem` is not free
  policy: the sidecar keeps a pooled connection to the backend, which hides UTCP's per-call
  connection cost. Read it as "policy hop plus connection reuse".
- **Tokens** (40 tools): the model-facing tool list is 3,247 tokens natively and through MCP,
  3,427 through UTCP (namespaced tool names). The discovery payload the client receives is
  larger for UTCP (5,297 vs 3,281), because the manual carries call templates.
- **Errors:** one failed call in 432,000: A5 (MCP gateway), medium payload, concurrency 32, local
  profile, round 5. It stays in the raw data and in that report's errors column.

> **How to read the intervals.** They are t-intervals over 10 per-round deltas
> ([METHODOLOGY M5](METHODOLOGY.md)), so they cover how much a result moves from round to round
> on this machine, not differences between machines or days. At concurrency 8 and 32 the single
> Python process that hosts every client is itself a bottleneck; one call at a time is the
> cleanest per-call comparison. Earlier versions of these reports resampled single calls and
> showed intervals about ten times narrower; that overstated the precision and has been corrected.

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

Each run writes `results/<run_id>/`: `raw.parquet` (every call), `blocks.parquet`,
`rss.parquet`, `footprint.parquet`, `tokens.parquet`, `calibration.parquet`, `meta.json`
(versions, hardware, machine id hash, config, seeds, realised block order), `conformance.json`,
`REPORT.md` and SVG charts. Reports are generated from the parquet files only and never edited
by hand.

The only secret the lab ever uses is the Anthropic key for the opt-in RQ3 run. Keep it out of
the repo: copy [`.env.example`](.env.example) to `.env` (git-ignored) and run
`uv run --env-file .env python -m llm.run`, or export `ANTHROPIC_API_KEY` in your shell.

## Watching a run live

Every run writes `live.jsonl` to its folder as it goes (one line per block, phase changes, the
end), and by default captures one untimed probe call per block at every lab server on that arm's
path. A small dashboard turns both into a live page:

```bash
uv run python -m dashboard            # serves http://127.0.0.1:8790, follows the newest run in results/
uv run python -m harness.bench --profile local
```

- **Header:** phase, round and block, ETA, error count, transport and options.
- **Live Δp50 over A0:** each arm's running extra latency for a chosen payload and concurrency,
  one dot per round. A running estimate; the report's intervals come when the run ends.
- **Calls and inspector:** one sample call per block, plus any block whose timed calls failed.
  Selecting a call shows every hop it took (for A5: client → MCP gateway → MCP server →
  backend) with request and response headers, JSON-RPC bodies and SSE frames, sizes, server
  time, and whether the connection was new or reused.

On a VM the dashboard listens on the VM's loopback only; open it from your laptop through an SSH
tunnel: `ssh -L 8790:127.0.0.1:8790 <vm>`, then `http://localhost:8790`. Finished runs replay
from their `live.jsonl`; runs from before this feature are listed as "no live log".

Capture happens before each block's warm-up, through the arm's own client, and the servers disarm
themselves afterwards, so no timed call is recorded or slowed. `--no-capture` turns it off (the
live log is still written). Capture files and per-run TLS keys are git-ignored; `live.jsonl` is
committed with a run.

**Does capture change the numbers?** No. Two back-to-back `local` runs on one VM and one commit
(`aad6055`, eight headline arms, 10 rounds, 144,000 calls each), one with capture and one with
`--no-capture`. Δp50 over A0 at one call at a time, small payload:

| | A1 | A1p | A3 | A4 | A4j | A5 | A6 |
|---|---|---|---|---|---|---|---|
| capture on | +0.00 | −0.64 | +2.72 | +4.79 | +4.44 | +7.32 | +2.44 |
| capture off | +0.05 | −0.71 | +2.69 | +4.88 | +4.53 | +7.39 | +2.37 |

Across all 21 arm × payload cells the difference is at most 0.19 ms, every one inside the
round-to-round interval, and it points both ways (capture-on lower in 15, higher in 6; mean
−0.05 ms). Both runs had 0 failed calls. Reports: [capture on](results/sensitivity/20261118T024403Z-local-b56aa9/REPORT.md),
[capture off](results/sensitivity/20261118T030543Z-local-b56aa9/REPORT.md).

## How to reproduce publishable numbers

1. **Use a clean Linux VM**, not a laptop (the reference setup is a GCP `e2-standard-4`, Ubuntu
   24.04). State the machine; `meta.json` records it anyway. Keep the checkout clean: put any
   helper scripts and logs outside the repo, or the run is stamped `+dirty`.
2. Run `make bench PROFILE=local`, then `PROFILE=netem` and `PROFILE=netem-remote`. To include
   the sensitivity arms in the same interleaved run, add them explicitly:
   `uv run python -m harness.bench --profile netem --arms A0,A1,A1p,A3,A4,A4j,A4h,A4l,A5,A6`.
   For a real network, use two VMs in different regions (same VPC, internal addresses, `nginx`
   installed on both for A1n/A4n). On the tool VM:
   `uv run python -m harness.toolside --public-host <its internal IP> --manifest toolside.json --tls`.
   Copy `toolside.json` to the agent VM and run
   `uv run python -m harness.bench --profile local --remote-tools toolside.json --tls --arms A0,A1,A1p,A3,A4,A5,A6,A1n,A4n --payloads small --concurrency 1`.
   Use `--tls`: `utcp-http` refuses plain HTTP to anything but loopback.
3. Read the **HTTP client floors** table before attributing any delta to a protocol: arms differ
   in HTTP library as shipped (utcp-http uses aiohttp with a new session per call, the MCP SDK
   uses httpx2, A0 uses httpx).
4. Do not compare numbers across runs as if they shared an interval. An interval covers
   round-to-round drift inside one run; put the arms you want to compare in the same run.
5. Optionally `make bench-llm` for RQ3, and `python -m llm.run --out results/<run_id>/llm`
   followed by `make report RUN=results/<run_id>` to fold it into that run's report.

## Committed reference runs

| Run | Machine | Profile | Use |
|---|---|---|---|
| [`20261110T190256Z-local-b56aa9`](results/reference/20261110T190256Z-local-b56aa9/REPORT.md) | GCP e2-standard-4 (4 vCPU Intel Xeon @ 2.20 GHz, 16 GB), Ubuntu 24.04 | local | **headline** |
| [`20261110T192357Z-netem-b56aa9`](results/reference/20261110T192357Z-netem-b56aa9/REPORT.md) | same VM | netem: 20 ms ± 5 ms in front of the backend | **headline** |
| [`20261110T203355Z-netem-remote-b56aa9`](results/reference/20261110T203355Z-netem-remote-b56aa9/REPORT.md) | same VM | netem-remote: 20 ms ± 5 ms in front of each client's first hop | **headline** |
| [`20261108T231003Z-local-b56aa9`](results/reference/20261108T231003Z-local-b56aa9/REPORT.md), [`20261108T232129Z-netem-b56aa9`](results/reference/20261108T232129Z-netem-b56aa9/REPORT.md) | another e2-standard-4 | local, netem | superseded: first headline pair, 3 rounds, 6 arms; carries the RQ3 mini-run |
| [`20261107T160451Z-local-5bb9e5`](results/reference/20261107T160451Z-local-5bb9e5/REPORT.md) | Windows 11 laptop | local | development only, do not quote |

The three headline runs come from commit `93a8d36` with a clean working tree and the same machine
id, 10 rounds of 200 measured calls per cell, and they passed the conformance gate. The earlier
pair came from commit `c6e269f` (recorded in their `meta.json` as `9ca078b`, its hash before a
message-only history rewrite; see [COMMIT_MAP.md](results/reference/COMMIT_MAP.md)) with 3 rounds.
Their measurements are unchanged and their reports were regenerated with the per-round interval.
The new numbers agree with them: A1 +21.83 vs +21.53 ms and A4 +4.70 vs +4.67 ms across the
network, with the earlier, wider intervals containing the new values.

The earlier local run also carries the **RQ3 mini-run** (`claude-opus-5-5`, 20 tasks × 3
repeats × 3 tool surfaces, 180 episodes, $11.31). Strict accuracy was 86.7% (native), 85.0%
(UTCP) and 88.3% (MCP), with overlapping CIs: no measurable difference. Treat it as a sanity
check, not a comparison. The model's first call was the right tool with the right arguments in
all 180 episodes, so the task set has no headroom, and the intervals span ±15 to 20 points, so
only a very large difference could have shown. Every failure was an extra call after the right
first call (search refinements and a repeated count, caused by the fake backend's unrealistic
responses; METHODOLOGY threat 9). UTCP's namespaced tool names cost about 600 more input tokens
per episode (~4%).

### Sensitivity: is UTCP's network cost the protocol or the plugin?

A1p, UTCP with one pooled connection, is in the headline runs (table above). An earlier separate
run on another fresh e2-standard-4 (commit `e52d716`, arms A0, A1, A1p, A4, 72,036 calls each, 0
errors, 3 rounds) reproduced the result: across the 20 ms network A1 was +21.82 ms, A1p −0.50 ms
[−1.48, +0.47] and A4 +4.81 ms. Reports:
[local](results/sensitivity/20261109T004545Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261109T005146Z-netem-b56aa9/REPORT.md).

### Sensitivity: does SSE framing cost MCP anything?

In `mcp` 2.3.0's 2026-07-28 mode the default server already answers fast calls with plain JSON;
SSE is only used if a handler emits a notification or runs past 15 s (ARMS.md, A4j). Arm A4j turns
on `json_response=True`, which skips that deferral machinery. From the headline runs, Δp50 over A0,
small payload:

| | A4 (default) | A4j (`json_response=True`) | Reading |
|---|---|---|---|
| same machine, c=1 | +4.39 ms [+3.98, +4.79] | +4.06 ms [+3.58, +4.54] | no measurable difference |
| `netem`, c=1 | +4.70 ms [+4.43, +4.97] | +4.49 ms [+4.21, +4.77] | no measurable difference |
| `netem-remote`, c=1 | +4.95 ms [+4.78, +5.13] | +4.70 ms [+4.47, +4.93] | no measurable difference |
| same machine, c=8 | +18.50 ms [+16.99, +20.01] | +12.71 ms [+11.40, +14.03] | JSON mode faster |
| `netem`, c=8 | +10.53 ms [+9.30, +11.75] | +8.25 ms [+7.78, +8.71] | JSON mode faster |

One call at a time, JSON mode's point estimates are about 0.2 to 0.3 ms lower, which is inside
the round-to-round spread. At concurrency 8 it is measurably faster, by roughly 2 to 6 ms,
presumably because the deferral machinery runs a sibling task per call. Neither changes the
comparison with UTCP at concurrency 1. An earlier pair of runs (commit `70b7b16`, 3 rounds)
pointed the same way: [local](results/sensitivity/20261109T022949Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261109T023636Z-netem-b56aa9/REPORT.md).

### Sensitivity: the high-level `MCPServer` API (A4h)

The headline MCP arms use the SDK's low-level `Server`, a best case. A4h serves the same tools from
typed functions on `MCPServer`, the API most servers are written with: Pydantic validates every
call's arguments, each tool publishes an `outputSchema`, and each result is sent twice (as
`structuredContent` and as indented JSON text). Δp50 over A0, one call at a time, A4 and A4h in the
same run (commit `e351758`, 10 rounds, one e2-standard-4):

| Payload | A4 (local / netem / netem-remote) | A4h (local / netem / netem-remote) | Reading |
|---|---|---|---|
| small, ≈200 B | +4.98 / +4.81 / +5.13 ms | +4.27 / +4.32 / +4.96 ms | no measurable difference |
| medium, ≈5 KB | +4.97 / +4.51 / +4.88 ms | +4.99 / +4.86 / +5.24 ms | no measurable difference |
| large, ≈100 KB | +5.93 / +5.95 / +6.59 ms | **+15.79 / +15.84 / +16.65 ms** | A4h about 10 ms slower |
| large, c=8 | +18.4 / +13.2 / +14.1 ms | **+65.4 / +67.8 / +65.5 ms** | A4h about 50 ms slower |

For typical small results the API choice costs nothing measurable; for large results, sending and
validating everything twice dominates. The model-facing tool list is also larger: 3,884 tokens for
40 tools against 3,247, because Pydantic adds `title` keys. Reports: [local](results/sensitivity/20261117T205350Z-local-b56aa9/REPORT.md), [netem](results/sensitivity/20261117T210445Z-netem-b56aa9/REPORT.md), [netem-remote](results/sensitivity/20261117T213224Z-netem-remote-b56aa9/REPORT.md).

### Sensitivity: the previous MCP protocol era (A4l)

The headline MCP arms speak 2026-07-28. A4l runs the same server code stateful, with the client in
`mode="legacy"`: it negotiates 2025-11-25 through `initialize`, keeps an `Mcp-Session-Id` and gets
SSE responses, the handshake era's defaults, on the same SDK (commit `6fd8fe9`, 10 rounds):

| Placement | A4, 2026-07-28 | A4l, 2025-11-25 |
|---|---|---|
| same machine, small | +4.71 ms [+4.40, +5.03] | +5.20 ms [+5.04, +5.36] |
| `netem`, small | +4.69 ms [+4.50, +4.88] | +5.52 ms [+5.29, +5.76] |
| **`netem-remote`, small** | +5.21 ms [+4.87, +5.55] | **+26.14 ms [+25.74, +26.54]** |
| `netem-remote`, large | +6.48 ms [+6.23, +6.73] | **+28.97 ms [+28.59, +29.36]** |

On one machine the older era costs about 0.5 to 1 ms more per call (2 to 15 ms more with 8 calls
in flight). With the MCP server 20 ms away it costs a whole extra round trip per call: the SDK
client in legacy mode closes its connection after each SSE response, although the server answers
`connection: keep-alive`, so every call opens a new connection
([tests/test_connections_per_call.py](tests/test_connections_per_call.py) counts ten for ten
calls). It is the same mechanism as stock UTCP's penalty, on the MCP side: MCP's flat cost across a
network holds for 2026-07-28 only. Reports: [local](results/sensitivity/20261117T220410Z-local-b56aa9/REPORT.md), [netem](results/sensitivity/20261117T221331Z-netem-b56aa9/REPORT.md), [netem-remote](results/sensitivity/20261117T224003Z-netem-remote-b56aa9/REPORT.md).

### Sensitivity: HTTPS, and a tool that takes 20 ms

Production tool traffic is HTTPS and real tools take time. These runs add both (`--tls`, TLS 1.3
with certificates verified by every client; `--tool-latency-ms 20 --tool-jitter-ms 5`). Same VM,
commit `0f12e2d`, 10 rounds, Δp50 over A0, small payload, one call at a time. The plain-HTTP
columns are the headline runs.

| Arm | Same machine, HTTP | Same machine, HTTPS | 20 ms away, HTTP | 20 ms away, HTTPS | 20 ms away, HTTPS, 20 ms tool |
|---|---|---|---|---|---|
| A1, UTCP (stock) | +0.00 ms | +2.75 ms | +21.60 ms | **+47.35 ms** | **+46.90 ms (+102%)** |
| A1p, UTCP (pooled) | −0.69 ms | −0.64 ms | −0.45 ms | −0.39 ms | −0.58 ms (−1%) |
| A3, MCP stdio | +2.55 ms | +3.01 ms | +3.00 ms | +2.90 ms | not run |
| A4, MCP HTTP | +4.39 ms | +5.30 ms | +4.95 ms | +5.34 ms | +5.69 ms (+12%) |
| A5, MCP + gateway | +6.79 ms | +7.92 ms | +7.37 ms | +8.01 ms | +8.31 ms (+18%) |
| A6, UTCP + sidecar | +2.24 ms | +5.30 ms | +23.89 ms | **+48.99 ms** | **+49.73 ms (+108%)** |
| A0's own p50 | 1.7 ms | 1.9 ms | 25.0 ms | 25.3 ms | 46.2 ms |

"20 ms away" is `netem-remote`: the network sits in front of each client's first hop. The last
column's percentages are the extra time as a share of A0's whole call.

- **A connection per call costs a TLS handshake too.** On one machine that is CPU work (+2.7 ms for
  stock UTCP); across a network it is a second round trip: stock UTCP pays two (TCP, then TLS),
  +47 ms per call. The client floors agree: the same GET takes 24.4 ms on a reused connection and
  72.1 ms with a new HTTPS session per call.
- **MCP over HTTP stays at about 5 to 6 ms** in every setting, because its connections are reused.
- **With a 20 ms tool behind the API**, stock UTCP doubles the time of a tool call; MCP adds 12%,
  MCP with a gateway 18%. Pooled UTCP stays at plain-HTTP cost.

Reports: [local, HTTPS](results/sensitivity/20261117T231335Z-local-tls-b56aa9/REPORT.md), [netem-remote, HTTPS](results/sensitivity/20261117T233550Z-netem-remote-tls-b56aa9/REPORT.md),
[netem-remote, HTTPS, 20 ms tool](results/sensitivity/20261118T005700Z-netem-remote-tls-tool20ms-b56aa9/REPORT.md).

### Across a real network, with and without an nginx gateway

Everything above ran on one VM with a simulated network. These runs move the tool side (backend,
MCP servers, gateway, sidecar, nginx) to a second VM in another region and run the clients on the
first, so every round trip, handshake and new connection crosses a real network
([ARMS.md](ARMS.md#across-a-real-network-the-tool-side-on-its-own-machine)). Both VMs are GCP
`e2-standard-4`; the agent's VM is in `europe-west1` (Belgium). All runs are HTTPS: `utcp-http`
refuses plain HTTP to anything but loopback, so across a real network UTCP only works over HTTPS.
A1n and A4n put an nginx reverse proxy, configured as gateways usually are, in front of the tools.

Δp50 over A0, one call at a time, small payload, 10 rounds, 2,000 calls per arm:

| Arm | tools 7.6 ms away (`europe-west4`) | same, 20 ms tool | tools 106 ms away (`us-east1`) | same, 20 ms tool |
|---|---|---|---|---|
| A1, UTCP (stock) | **+17.58 ms** [+17.43, +17.73] (+177%) | **+17.72 ms** [+17.62, +17.81] (+58%) | **+201.48 ms** [+200.92, +202.04] (+197%) | **+200.38 ms** [+198.04, +202.71] (+164%) |
| A1n, UTCP through nginx | **+17.81 ms** [+17.67, +17.95] (+179%) | **+18.00 ms** [+17.93, +18.07] (+59%) | **+201.93 ms** [+201.46, +202.39] (+198%) | **+200.27 ms** [+198.41, +202.13] (+164%) |
| A6, UTCP + policy sidecar | +20.33 ms [+20.16, +20.50] (+205%) | +20.62 ms [+20.49, +20.74] (+67%) | +204.49 ms [+204.03, +204.94] (+200%) | +202.92 ms [+201.28, +204.55] (+166%) |
| A1p, UTCP, pooled session | −0.62 ms [−0.74, −0.50] (−6%) | −0.63 ms [−0.68, −0.57] (−2%) | −0.56 ms [−0.78, −0.33] (−1%) | −0.71 ms [−1.01, −0.41] (−1%) |
| A3, MCP stdio | +2.72 ms [+2.56, +2.89] (+27%) | +2.83 ms [+2.74, +2.91] (+9%) | +3.34 ms [+3.00, +3.69] (+3%) | +2.48 ms [+0.52, +4.43] (+2%) |
| A4, MCP Streamable HTTP | +5.04 ms [+4.96, +5.12] (+51%) | +5.26 ms [+5.18, +5.34] (+17%) | +5.00 ms [+4.74, +5.26] (+5%) | +5.42 ms [+5.14, +5.69] (+4%) |
| A4n, MCP through nginx | +5.28 ms [+5.12, +5.45] (+53%) | +5.58 ms [+5.53, +5.64] (+18%) | +5.43 ms [+5.18, +5.68] (+5%) | +4.88 ms [+3.03, +6.74] (+4%) |
| A5, MCP + policy gateway | +7.90 ms [+7.81, +7.99] (+80%) | +8.22 ms [+8.13, +8.30] (+27%) | +8.13 ms [+7.84, +8.43] (+8%) | +7.83 ms [+6.08, +9.57] (+6%) |
| A0's own p50 | 9.9 ms | 30.6 ms | 102.1 ms | 122.0 ms |

- **The simulated results hold on a real network.** Stock UTCP pays two extra round trips per
  call over HTTPS (TCP, then TLS) plus the handshake's CPU; MCP over HTTP stays at about 5 ms;
  pooled UTCP stays at plain-HTTP cost.
- **A gateway in front of the tools does not hide UTCP's cost.** nginx reuses its own connections
  to the backend, but the client still opens a new connection to nginx for every call, and that
  is the hop that crosses the network. nginx itself costs either protocol less than half a millisecond.

Reports: [7.6 ms](results/sensitivity/20261128T025321Z-local-remote-tools-tls-8a4d9c/REPORT.md),
[7.6 ms, 20 ms tool](results/sensitivity/20261128T030523Z-local-remote-tools-tls-tool20ms-8a4d9c/REPORT.md),
[106 ms](results/sensitivity/20261128T025332Z-local-remote-tools-tls-7d6159/REPORT.md),
[106 ms, 20 ms tool](results/sensitivity/20261128T042036Z-local-remote-tools-tls-tool20ms-7d6159/REPORT.md).

### Sensitivity: would Toxiproxy have shown the UTCP penalty?

No. The same arms with `NETEM_IMPL=toxiproxy` (Toxiproxy 2.13.0, 10 ms ± 2 ms each way):

| Across the simulated network | built-in proxy | Toxiproxy |
|---|---|---|
| A1, stock UTCP, Δp50 over A0 (c=1, small) | +21.82 ms [+20.74, +22.90] | +0.57 ms [+0.53, +0.60] |
| calibration: aiohttp, new session per call | 46.0 ms | 22.8 ms |
| calibration: aiohttp, reused connection | 23.7 ms | 21.7 ms |

Toxiproxy completes the client's TCP handshake locally and delays only the bytes, so a new
connection per call costs almost nothing extra and UTCP's network penalty disappears from the
measurement. That is why the lab's default network model is its own proxy, which charges one
round trip per new connection (METHODOLOGY M7). It models plain TCP; HTTPS would add at least one
more round trip for TLS, so the real cost of a connection per call is higher than measured here.
Report: [toxiproxy](results/sensitivity/20261109T025540Z-netem-b56aa9/REPORT.md).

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
confidence intervals over rounds, shuffled rounds and a replication on a second VM.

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
backend/   FastAPI fake backend, catalogue, tool generator, payload sizing, faults
arms/      one module per arm, MCP server, model-facing adapters
policy/    policy.yaml, decision engine, audit log, gateway (A5), sidecar (A6)
harness/   lab processes, conformance, runner, stats, RSS, footprint, tokens, netem, calibration,
           nginx (A1n/A4n), toolside (the tool side on its own machine, for real-network runs)
llm/       provider interface, golden set, agent loop, scorer, replay
report/    REPORT.md + SVG charts from parquet
results/   gitignored except the committed reference and sensitivity runs
tests/     offline tests (localhost only)
```

## Licence

[Apache-2.0](LICENSE), except [`arms/utcp_pooled_protocol.py`](arms/utcp_pooled_protocol.py),
which is derived from utcp-http and stays under its original MPL-2.0 licence (see
[NOTICE](NOTICE)).
