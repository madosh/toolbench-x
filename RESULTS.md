# Results in detail

The [README](README.md) gives the key findings and one summary table. This page has every
measured setting, the intervals, the reasoning behind each reading and a link to each run's
report. Every report is generated from that run's parquet files and never edited by hand.

- [How to read these numbers](#how-to-read-these-numbers)
- [Headline runs](#headline-runs): same machine and a simulated 20 ms network
- [Is it the protocol or the plugin?](#is-it-the-protocol-or-the-plugin)
- [HTTPS, and a tool that takes 20 ms](#https-and-a-tool-that-takes-20-ms)
- [Across a real network, with and without an nginx gateway](#across-a-real-network-with-and-without-an-nginx-gateway)
- [The previous MCP protocol era (A4l)](#the-previous-mcp-protocol-era-a4l)
- [The high-level `MCPServer` API (A4h)](#the-high-level-mcpserver-api-a4h)
- [Does SSE framing cost MCP anything? (A4j)](#does-sse-framing-cost-mcp-anything-a4j)
- [Would Toxiproxy have shown the UTCP penalty?](#would-toxiproxy-have-shown-the-utcp-penalty)
- [Does live capture change the numbers?](#does-live-capture-change-the-numbers)
- [Committed reference runs](#committed-reference-runs), including the RQ3 mini-run

## How to read these numbers

Unless a table says otherwise: extra latency per tool call over a plain HTTP call (A0), p50, one
call at a time, small payload, 10 rounds, 95% intervals.

The intervals are t-intervals over 10 per-round deltas ([METHODOLOGY M5](METHODOLOGY.md)), so
they cover how much a result moves from round to round on this machine, not differences between
machines or days. Do not compare numbers from different runs as if they shared an interval. At
concurrency 8 and 32 the single Python process that hosts every client is itself a bottleneck;
one call at a time is the cleanest per-call comparison. Earlier versions of these reports
resampled single calls and showed intervals about ten times narrower; that overstated the
precision and has been corrected.

## Headline runs

Three profiles on one GCP `e2-standard-4` (Ubuntu 24.04), one clean commit, `utcp 1.2.0`,
`utcp-http 1.1.14`, `mcp 2.3.0`, 8 arms, 10 rounds, 144,000 calls per run, conformance gate passed
(216 checks):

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
  both placements. With the MCP server remote, MCP HTTP is +4.95 ms, within about half a
  millisecond of its same-machine +4.39 ms. In `netem-remote` the UTCP sidecar (A6) is remote too,
  so the UTCP client pays the same extra round trip to reach it.
- **Pooling removes UTCP's penalty** (A1p); see
  [the protocol or the plugin?](#is-it-the-protocol-or-the-plugin).

Reports: [local](results/reference/20261110T190256Z-local-b56aa9/REPORT.md),
[netem](results/reference/20261110T192357Z-netem-b56aa9/REPORT.md),
[netem-remote](results/reference/20261110T203355Z-netem-remote-b56aa9/REPORT.md).

### Where the simulated network sits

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

`PROFILE=netem` models remote tools with the protocol servers running next to the agent; there
the MCP arms' network hop is the lab-written server's pooled connection to the backend, not the
MCP SDK's client. `PROFILE=netem-remote` models remote protocol servers running next to the
tools, so each protocol's own client makes the network hop. Claims about MCP and UTCP clients over
a network come from `netem-remote`.

### Governance

Cost added by the policy and audit hop: A6 − A1 for UTCP and A5 − A4 for MCP.

| | UTCP + sidecar | MCP + gateway | Reading |
|---|---|---|---|
| same machine | +2.24 ms [+2.18, +2.29] | +2.41 ms [+2.00, +2.82] | no measurable difference |
| `netem` | −19.26 ms [−19.54, −18.97] | +2.53 ms [+2.35, +2.70] | UTCP sidecar "cheaper" |
| `netem-remote` | +2.29 ms [+1.95, +2.63] | +2.41 ms [+2.15, +2.67] | no measurable difference |

When the policy hop is on the same side of the network for both protocols (same machine, or
`netem-remote`), it costs about 2.2 to 2.4 ms either way. The −19 ms in `netem` is not free
policy: the sidecar keeps a pooled connection to the backend, which hides UTCP's per-call
connection cost. Read it as "policy hop plus connection reuse".

### Tokens and errors

- **Tokens** (40 tools): the model-facing tool list is 3,247 tokens natively and through MCP,
  3,427 through UTCP (namespaced tool names). The discovery payload the client receives is
  larger for UTCP (5,297 vs 3,281), because the manual carries call templates.
- **Errors:** one failed call in 432,000: A5 (MCP gateway), medium payload, concurrency 32, local
  profile, round 5. It stays in the raw data and in that report's errors column.

## Is it the protocol or the plugin?

The plugin. Independent of any timing, a test counts the TCP connections each client opens per
call ([tests/test_connections_per_call.py](tests/test_connections_per_call.py)). Stock UTCP (A1,
A6) opens a new one for every call, because the Python `utcp-http` plugin creates a new aiohttp
session per call. Plain httpx (A0), pooled UTCP (A1p) and the MCP SDK client in its current mode
(A4, A5) reuse theirs. A new connection costs a round trip before the request can be sent:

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

A1p is the same UTCP client with one pooled session
([`arms/utcp_pooled_protocol.py`](arms/utcp_pooled_protocol.py)). It is at or just below plain
HTTP in every setting measured, because aiohttp on a reused connection is slightly faster than
A0's httpx (see the calibration table in each report). An earlier separate run on another fresh
e2-standard-4 (commit `e52d716`, arms A0, A1, A1p, A4, 72,036 calls each, 0 errors, 3 rounds)
reproduced the result: across the 20 ms network A1 was +21.82 ms, A1p −0.50 ms [−1.48, +0.47] and
A4 +4.81 ms. Reports: [local](results/sensitivity/20261109T004545Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261109T005146Z-netem-b56aa9/REPORT.md).

## HTTPS, and a tool that takes 20 ms

Production tool traffic is HTTPS and real tools take time. These runs add both (`--tls`, TLS 1.3
with certificates verified by every client; `--tool-latency-ms 20 --tool-jitter-ms 5`). Same VM,
commit `0f12e2d`, 10 rounds. The plain-HTTP columns are the headline runs.

| Arm | Same machine, HTTP | Same machine, HTTPS | 20 ms away, HTTP | 20 ms away, HTTPS | 20 ms away, HTTPS, 20 ms tool |
|---|---|---|---|---|---|
| A1, UTCP (stock) | +0.00 ms | +2.75 ms | +21.60 ms | **+47.35 ms** | **+46.90 ms (+102%)** |
| A1p, UTCP (pooled) | −0.69 ms | −0.64 ms | −0.45 ms | −0.39 ms | −0.58 ms (−1%) |
| A3, MCP stdio | +2.55 ms | +3.01 ms | +3.00 ms | +2.90 ms | not run |
| A4, MCP HTTP | +4.39 ms | +5.30 ms | +4.95 ms | +5.34 ms | +5.69 ms (+12%) |
| A5, MCP + gateway | +6.79 ms | +7.92 ms | +7.37 ms | +8.01 ms | +8.31 ms (+18%) |
| A6, UTCP + sidecar | +2.24 ms | +5.30 ms | +23.89 ms | **+48.99 ms** | **+49.73 ms (+108%)** |
| A0's own p50 | 1.7 ms | 1.9 ms | 25.0 ms | 25.3 ms | 46.2 ms |

"20 ms away" is `netem-remote`. The last column's percentages are the extra time as a share of
A0's whole call.

- **A connection per call costs a TLS handshake too.** On one machine that is CPU work (+2.7 ms for
  stock UTCP); across a network it is a second round trip: stock UTCP pays two (TCP, then TLS),
  +47 ms per call. The client floors agree: the same GET takes 24.4 ms on a reused connection and
  72.1 ms with a new HTTPS session per call.
- **MCP over HTTP stays at about 5 to 6 ms** in every setting, because its connections are reused.
- **With a 20 ms tool behind the API**, stock UTCP doubles the time of a tool call; MCP adds 12%,
  MCP with a gateway 18%. Pooled UTCP stays at plain-HTTP cost.

Reports: [local, HTTPS](results/sensitivity/20261117T231335Z-local-tls-b56aa9/REPORT.md),
[netem-remote, HTTPS](results/sensitivity/20261117T233550Z-netem-remote-tls-b56aa9/REPORT.md),
[netem-remote, HTTPS, 20 ms tool](results/sensitivity/20261118T005700Z-netem-remote-tls-tool20ms-b56aa9/REPORT.md).

## Across a real network, with and without an nginx gateway

These runs move the tool side (backend, MCP servers, gateway, sidecar, nginx) to a second VM in
another region and run the clients on the first, so every round trip, handshake and new
connection crosses a real network
([ARMS.md](ARMS.md#across-a-real-network-the-tool-side-on-its-own-machine)). Both VMs are GCP
`e2-standard-4`; the agent's VM is in `europe-west1` (Belgium). All runs are HTTPS: `utcp-http`
refuses plain HTTP to anything but loopback, so across a real network UTCP only works over HTTPS.
A1n and A4n put an nginx reverse proxy, configured as gateways usually are, in front of the tools.
10 rounds, 2,000 calls per arm:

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

## The previous MCP protocol era (A4l)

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
network holds for 2026-07-28 only. A4l was not run on the real network. Reports:
[local](results/sensitivity/20261117T220410Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261117T221331Z-netem-b56aa9/REPORT.md),
[netem-remote](results/sensitivity/20261117T224003Z-netem-remote-b56aa9/REPORT.md).

## The high-level `MCPServer` API (A4h)

The headline MCP arms use the SDK's low-level `Server`, a best case. A4h serves the same tools from
typed functions on `MCPServer`, the API most servers are written with: Pydantic validates every
call's arguments, each tool publishes an `outputSchema`, and each result is sent twice (as
`structuredContent` and as indented JSON text). A4 and A4h in the same run (commit `e351758`, 10
rounds, one e2-standard-4):

| Payload | A4 (local / netem / netem-remote) | A4h (local / netem / netem-remote) | Reading |
|---|---|---|---|
| small, ≈200 B | +4.98 / +4.81 / +5.13 ms | +4.27 / +4.32 / +4.96 ms | no measurable difference |
| medium, ≈5 KB | +4.97 / +4.51 / +4.88 ms | +4.99 / +4.86 / +5.24 ms | no measurable difference |
| large, ≈100 KB | +5.93 / +5.95 / +6.59 ms | **+15.79 / +15.84 / +16.65 ms** | A4h about 10 ms slower |
| large, c=8 | +18.4 / +13.2 / +14.1 ms | **+65.4 / +67.8 / +65.5 ms** | A4h about 50 ms slower |

For typical small results the API choice costs nothing measurable; for large results, sending and
validating everything twice dominates. The model-facing tool list is also larger: 3,884 tokens for
40 tools against 3,247, because Pydantic adds `title` keys. Reports:
[local](results/sensitivity/20261117T205350Z-local-b56aa9/REPORT.md),
[netem](results/sensitivity/20261117T210445Z-netem-b56aa9/REPORT.md),
[netem-remote](results/sensitivity/20261117T213224Z-netem-remote-b56aa9/REPORT.md).

## Does SSE framing cost MCP anything? (A4j)

In `mcp` 2.3.0's 2026-07-28 mode the default server already answers fast calls with plain JSON;
SSE is only used if a handler emits a notification or runs past 15 s (ARMS.md, A4j). Arm A4j turns
on `json_response=True`, which skips that deferral machinery. From the headline runs:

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

## Would Toxiproxy have shown the UTCP penalty?

No. The same arms with `NETEM_IMPL=toxiproxy` (Toxiproxy 2.13.0, 10 ms ± 2 ms each way):

| Across the simulated network | built-in proxy | Toxiproxy |
|---|---|---|
| A1, stock UTCP, Δp50 over A0 (c=1, small) | +21.82 ms [+20.74, +22.90] | +0.57 ms [+0.53, +0.60] |
| calibration: aiohttp, new session per call | 46.0 ms | 22.8 ms |
| calibration: aiohttp, reused connection | 23.7 ms | 21.7 ms |

Toxiproxy completes the client's TCP handshake locally and delays only the bytes, so a new
connection per call costs almost nothing extra and UTCP's network penalty disappears from the
measurement. That is why the lab's default network model is its own proxy, which charges one
round trip per new connection (METHODOLOGY M7). Over HTTPS the TLS handshake adds a second round
trip; see [HTTPS](#https-and-a-tool-that-takes-20-ms). Report:
[toxiproxy](results/sensitivity/20261109T025540Z-netem-b56aa9/REPORT.md).

## Does live capture change the numbers?

No. By default each run captures one untimed probe call per block for the
[live dashboard](README.md#watching-a-run-live). Two back-to-back `local` runs on one VM and one
commit (`aad6055`, eight headline arms, 10 rounds, 144,000 calls each), one with capture and one
with `--no-capture`:

| | A1 | A1p | A3 | A4 | A4j | A5 | A6 |
|---|---|---|---|---|---|---|---|
| capture on | +0.00 | −0.64 | +2.72 | +4.79 | +4.44 | +7.32 | +2.44 |
| capture off | +0.05 | −0.71 | +2.69 | +4.88 | +4.53 | +7.39 | +2.37 |

Across all 21 arm × payload cells the difference is at most 0.19 ms, every one inside the
round-to-round interval, and it points both ways (capture-on lower in 15, higher in 6; mean
−0.05 ms). Both runs had 0 failed calls. Reports:
[capture on](results/sensitivity/20261118T024403Z-local-b56aa9/REPORT.md),
[capture off](results/sensitivity/20261118T030543Z-local-b56aa9/REPORT.md).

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

On the Windows laptop the cost of an async loopback call varied a lot by HTTP library and between
sessions (httpx p50 ~1.9–5.5 ms, aiohttp keep-alive ~0.7 ms), which moves A0 and every httpx hop;
its report says so with that run's own calibration numbers.

### RQ3 mini-run

The earlier local run also carries the RQ3 mini-run (`claude-opus-5-5`, 20 tasks × 3 repeats × 3
tool surfaces, 180 episodes, $11.31). Strict accuracy was 86.7% (native), 85.0% (UTCP) and 88.3%
(MCP), with overlapping CIs: no measurable difference. Treat it as a sanity check, not a
comparison. The model's first call was the right tool with the right arguments in all 180
episodes, so the task set has no headroom, and the intervals span ±15 to 20 points, so only a very
large difference could have shown. Every failure was an extra call after the right first call
(search refinements and a repeated count, caused by the fake backend's unrealistic responses;
METHODOLOGY threat 9). UTCP's namespaced tool names cost about 600 more input tokens per episode
(~4%).
