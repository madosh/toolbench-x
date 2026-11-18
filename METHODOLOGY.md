# Methodology

These rules protect the integrity of every number this lab publishes. Each rule names the
code that enforces it. If code and this file disagree, that is a bug; fix one so they match.

## Rules

**M1 — Pinned, aged dependencies; recorded environment.**
Every dependency is pinned to an exact version uploaded at least 14 days before the build
date (2026-11-07 → cutoff 2026-10-24). Transitive dependencies are held to the same cutoff by
`[tool.uv] exclude-newer` and frozen in `uv.lock`. Every results file records the resolved
package versions, Python version, OS, CPU model, core count and RAM, plus a hash of the machine's
own id and its boot time, so two runs can be shown to come from different machines even when
the hostnames match.
*Enforced by:* `pyproject.toml`, `uv.lock`, `harness/meta.py`.

**M2 — Deltas over A0, not absolute latency.**
Overhead is reported as `percentile(arm) − percentile(A0)` within the same profile, payload
and concurrency. Absolute numbers appear only in the raw data and an appendix table.
*Enforced by:* `harness/stats.py::delta_ci`, `report/`.

**M3 — Warm-up discarded; fixed measured counts.**
Each block (one arm × payload × concurrency × round) starts with `warmup` calls (default
200) that are executed and discarded. Measured calls: v0.1 default **2,000 per cell in total,
split evenly across 10 rounds** (200 per round). Runs committed before 2026-11-10 used 3 rounds
of 667; their reports say so and their intervals are correspondingly wide.
*Enforced by:* `harness/runner.py`, `harness/config.py`.

**M4 — Concurrency levels and histograms.**
Concurrency levels 1, 8, 32. Latencies go into HDR histograms (1 µs – 60 s, 3 significant
digits) and the report gives p50, p95, p99 and max. Raw per-call values are also kept, so any
statistic can be recomputed.
*Enforced by:* `harness/stats.py`, `harness/runner.py`.

**M5 — Confidence intervals over rounds; overlap means "no measurable difference".**
The round is the unit of evidence. For each round the lab takes `percentile(arm) −
percentile(A0)`; the reported delta is the mean of those per-round deltas and its 95% CI is a
t-interval over them. If a delta's CI contains 0 the report says *no measurable overhead*. If
two arms' CIs overlap the report says *no measurable difference* and does not rank them.

*Why not resample single calls:* v0.1 first used a bootstrap over individual calls, stratified
by round. Calls inside one block share whatever the machine was doing at that moment, so they
are not independent, and those intervals came out about ten times narrower than the spread
between rounds: the same arm on the same machine type gave +4.42, +4.82 and +4.99 ms in three
runs, each with a ±0.03 ms interval. The per-round interval does cover that spread
(`tests/test_stats.py` has the regression and a coverage test). It still describes one run on
one machine; differences between machines or days need separate runs.
*Enforced by:* `harness/stats.py::delta_ci`, `harness/stats.py::compare_words`.

**M6 — Randomised interleaving across rounds.**
Within each round the order of all cells is shuffled with a seeded RNG (seed recorded in
`meta.json` together with the realised order), so thermal drift and background noise cannot
consistently favour whichever arm runs first. All arm processes stay up for the whole run.
*Enforced by:* `harness/runner.py::schedule`.

**M7 — Network realism profiles.**
Both add 20 ms ± 5 ms RTT (10 ms ± 2.5 ms per direction), and every arm crosses the simulated
network exactly once. They differ in where it sits, because that decides whose code makes the
network hop:

- `PROFILE=netem`: in front of the backend. The tools are remote; the MCP server, gateway and
  sidecar run next to the agent. The MCP arms' network hop is the lab-written server's pooled
  httpx client, so this profile does not exercise the MCP SDK's client over a network.
- `PROFILE=netem-remote`: in front of whatever each client talks to first (backend, MCP server,
  gateway, sidecar), which then reach the backend directly. The protocol servers are remote,
  next to the tools, and each protocol's own client library makes the network hop. The stdio
  server (A3) is local by definition and reaches the backend through the proxy in both.

The implementation and placement used are recorded in `meta.json`. The model charges one round
trip for a new connection (plain TCP). HTTPS adds at least one more for TLS, so the cost of
opening a connection per call is understated relative to a real HTTPS deployment, unless the run
uses `--tls`.

**HTTPS (`--tls`).** Every lab server (backend, MCP servers, gateway, sidecar) serves HTTPS with
a certificate signed by a CA generated for that run (`harness/tls.py`), and every client verifies
it through the standard `SSL_CERT_FILE` trust (plus aiohttp's import-time context in the harness
process). Servers negotiate TLS 1.3. The proxy forwards TCP bytes, so the TLS handshake crosses
the simulated network like any other bytes: a new connection then costs two round trips, one
for TCP and one for TLS. Runs with it carry `-tls` in their id. `tests/test_tls.py` checks that
every arm passes conformance over verified HTTPS, in both placements.

**A slow tool (`--tool-latency-ms`, `--tool-jitter-ms`).** The backend then waits that long in
every tool call before answering, standing in for a real API's own work (a database query, a
downstream service). Protocol overhead does not change; its share of the call does. Every RQ1
table reports Δp50 as a percentage of A0's p50 for that reason. Runs carry `-tool<N>ms` in
their id.

*Deviation from the brief, on purpose:* the default implementation is the built-in proxy
(`harness/netem_proxy.py`), not Toxiproxy. Toxiproxy's latency toxic delays bytes but not
TCP connection setup, so an arm that opens a new connection per call (A1, because `utcp-http`
creates an `aiohttp.ClientSession` per request) would get its handshakes for free and look
better than it would on a real network. The built-in proxy also charges one RTT when a new
connection opens. Toxiproxy stays available with `NETEM_IMPL=toxiproxy` (integer ms only:
10 ± 2 per direction, `netem` placement only) for anyone who wants to compare. Measured (run
`results/sensitivity/20261109T025540Z-netem-b56aa9`): under Toxiproxy 2.13.0 stock A1 drops from
+21.8 ms to +0.57 ms over A0, and an aiohttp session per call costs 22.8 ms against 21.7 ms
with a reused connection, so Toxiproxy indeed hides the per-connection cost.
Independent of any timing, `tests/test_connections_per_call.py` counts the TCP connections each
client opens per call: one per call for stock `utcp-http` (A1, A6), none after the first for A0,
A1p and the MCP SDK client (A4, A5).
*Enforced by:* `harness/lab.py`, `harness/netem_proxy.py`, `tests/test_netem_placement.py`,
`tests/test_connections_per_call.py`.

**M8 — Memory and cold start.**
RSS of each server process (backend, MCP HTTP server, gateway, sidecar, stdio server) is
sampled every 100 ms during every block. Client RSS is measured per arm in a fresh child
process that sets up only that arm (`harness/footprint.py`). Cold start is from process
spawn to first successful call, measured in the same child.
*Enforced by:* `harness/rss.py`, `harness/footprint.py`.

**M9 — Token counting.**
For each arm and catalogue size the lab serialises (a) the discovery payload the client
receives and (b) the model-facing tool list the arm's adapter would send to a model, and
counts both with tiktoken `o200k_base`. With an API key and `--provider-tokens`, it also
calls the provider's token counter and records that next to o200k.
*Enforced by:* `harness/tokens.py`.

**M10 — Raw data first; generated reports only.**
Every measurement is written to `results/<run_id>/*.parquet`. Charts and tables come only
from those files via `python -m report`. Reports are never hand-edited.
*Enforced by:* `report/`.

**M11 — One command per run.**
`make bench PROFILE=local` or `make bench PROFILE=netem` reproduces a full run, conformance
gate included.
*Enforced by:* `Makefile`, `harness/bench.py`.

**M12 — Conformance gates measurement.**
Before any measured call the runner executes the conformance probe set and aborts on any
byte difference between arms.
*Enforced by:* `harness/conformance.py`, `harness/bench.py`.

**M13 — Equal treatment.**
No arm gets tuning the others don't. Library defaults everywhere, except the settings listed
below under "Configuration per arm", each with its reason.

**M14 — HTTP client calibration.**
Every run measures the same GET through each HTTP library the arms use (httpx keep-alive,
httpx2 keep-alive, aiohttp keep-alive, aiohttp session per call) at concurrency 1. It is
context, not an arm: it shows how much of an arm's delta is client-library cost. Reason:
on the Windows development machine httpx's async client took between ~1.9 ms and ~5.5 ms per
loopback call depending on the session, against ~0.7 ms for aiohttp keep-alive; in one smoke
run that was enough to make A1 *faster* than the A0 baseline.
*Enforced by:* `harness/calibration.py`, `report/build.py`.

**M15 — LLM runs (RQ3).**
Current Claude models reject sampling parameters, so "temperature 0" is not available;
determinism is replaced by 3 repeats per task with task-clustered bootstrap CIs. No refusal
fallback (it would swap models mid-measurement). Arm order is shuffled per run like M6.
*Enforced by:* `llm/providers.py`, `llm/run.py`, `harness/stats.py::cluster_bootstrap_mean`.

## Configuration per arm

Only settings that differ from a library default are listed.

| Arm | Setting | Default | Used | Reason |
|---|---|---|---|---|
| A3, A4, A5 | MCP client `mode` | `"auto"` (probes `server/discover`) | `"2026-07-28"` | Pins the revision under test; without it a connection could fall back to the legacy handshake era. Only affects connect, not calls. |
| A4, A5 | MCP server `stateless_http` | `False` | `True` | The brief tests MCP's stateless 2026-07-28 mode. |
| A4, A5 | MCP server `json_response` | `False` | `False` (unchanged) | Listed because it is the obvious knob to tune. In 2026-07-28 mode `mcp` 2.3.0 answers fast calls with plain JSON even when it is `False` (SSE is deferred until a notification or 15 s); the cost of that deferral is measured by sensitivity arm A4j. |
| A4j (sensitivity only) | MCP server `json_response` | `False` | `True` | Deliberately non-default: measures what the default's deferred-SSE machinery costs. Never part of a headline comparison. |
| A4h (sensitivity only) | MCP server API | — | high-level `MCPServer`, typed tool functions, `log_level="WARNING"` | Measures the idiomatic server path (argument validation, `outputSchema`, result sent as structured and text content) against A4's low-level `Server`. The log level matches the logging reset below. Never part of a headline comparison. |
| A4l (sensitivity only) | MCP client `mode`; server `stateless_http` | `"auto"`; `False` | `"legacy"` (negotiates 2025-11-25); `False` (stateful, the era's default) | Measures the previous protocol era with the same SDK. Never part of a headline comparison. |
| A3 | stdio server command | — | `python -m arms.mcp_server --stdio` | Needed to work at all. |
| A1, A6 | UTCP manual call template | — | `http`, `GET <base>/utcp` | Needed to work at all. |
| A1p (sensitivity only) | utcp-http session handling | new `ClientSession` per call | one pooled session, `DummyCookieJar` | Deliberately non-default: the arm exists to measure what A1's per-call session costs. Never part of a headline comparison. |
| all arms | live log and probe capture (`harness/live.py`, `harness/capture.py`) | — | on; `--no-capture` turns capture off | For the live dashboard. After each block the harness appends one line to `live.jsonl`. Before each block's warm-up it makes one untimed probe call through the arm, and every lab server on the arm's path records that request and response, then disarms. Nothing runs during timed calls; unarmed servers only note the client address. Before capture is relied on for headline runs, two back-to-back local runs with and without it must agree within the round-to-round interval (dashboard design, section 2a). |
| all lab servers | uvicorn `timeout_keep_alive` | 5 s | 30 s (`harness/serving.py`) | uvicorn's 5 s equals the idle expiry of httpx and httpx2 (aiohttp's is 15 s), so a client could reuse a connection at the moment the server closed it. In the MCP SDK client that error surfaces in a background task and ends the run; it also caused the rare `RemoteProtocolError` on lab-written hops. A server timeout above every client's expiry removes the race for all arms alike. It only affects idle connections; each block's warm-up reconnects before timing. Applies from commit after `56cb3b8`; earlier runs used 5 s. |
| all | root + library loggers | INFO once `utcp` is imported | WARNING | `utcp` calls `logging.basicConfig(level=INFO)` at import, which makes every HTTP library in the process log every request. Reset for all arms alike (`arms/quiet.py`) so no arm pays log formatting cost that a real deployment would configure away. |

Settings that are *not* tuned and are worth knowing:

- **UTCP's HTTP plugin opens a new `aiohttp.ClientSession` per call** (no connection reuse).
  That is the library's documented behaviour and it is measured as is. It is the most likely
  source of any A1/A6 latency delta and is called out in ARMS.md.
- The MCP SDK uses `httpx2` and keeps connections alive; A0 uses `httpx` with default
  keep-alive. HTTP client library differences are part of each arm's measured cost.
- The MCP server, gateway and sidecar call their upstream with one shared keep-alive
  `httpx.AsyncClient` per process, written the way a typical service would.

## What the numbers can and cannot claim

- **Can:** overhead deltas on the stated hardware and versions; token cost of each tool
  surface; accuracy differences with CIs on the stated golden set; the cost of governance
  parity.
- **Cannot:** "UTCP is X% faster in production"; anything about scale beyond one machine;
  accuracy on tasks unlike the golden set; anything about protocol versions not pinned here.

## Known threats to validity

Generated into every REPORT.md from `meta.json`, plus these standing ones:

1. Single machine: client, servers and backend share CPU; at concurrency 32 they compete.
2. Python implementations only; other SDKs may behave differently.
3. Fake backend: no real database or business logic; server-side work is near zero, which
   maximises the visible share of protocol overhead. `--tool-latency-ms` adds a fixed tool time
   to show that share against a slower tool; it is still a wait, not real work on the CPU.
4. Loopback networking in the `local` profile; the `netem` profiles are a simple latency model
   (no loss, no bandwidth cap). Without `--tls` a new connection costs one round trip, not two
   or more; with it, TLS 1.3 adds one. TLS 1.2 and session resumption are not modelled.
   Results from one placement of the network do not transfer to the other (M7).
5. Intervals describe round-to-round variation inside one run on one machine. They say nothing
   about other machines or days; that needs a second run. With few rounds (the runs committed
   before 2026-11-10 have 3) the intervals are wide and small deltas cannot be told from zero.
6. Windows: async HTTP client cost there is high and varies between sessions (M14). Windows
   runs are for development; headline numbers come from a Linux VM.
7. Arms differ in HTTP client library as shipped (aiohttp for utcp-http, httpx2 for the MCP
   SDK, httpx for A0 and lab-owned hops); see the calibration table before attributing a
   delta to the protocol.
8. Lab-owned keep-alive hops can race: under the netem profile, roughly one call in 100,000
   fails when a pooled upstream connection (MCP server → backend through the latency proxy) is
   closed as it is reused. Failures are kept in the raw data and shown per cell, never dropped.
9. RQ3 (v0.1): the fake backend's search results have random-word titles and generated `count_*`
   tools return a stub without a number. In the reference run every "extra call" failure came
   from the model refining a search or re-asking a count after such a response; its first call
   was the right tool with the right arguments in all 180 episodes. The strict score is kept as
   pre-registered; v0.2 makes these responses query-relevant. Read the mini-run as a sanity
   check, not a comparison: with a perfect first call everywhere the task set has no headroom,
   and with 20 tasks the intervals span ±15 to 20 points, so only a very large difference
   between surfaces could have shown.
10. Closed-loop load: each worker sends its next call when the previous one returns, so a slow
    call delays the calls behind it instead of piling up. Tail percentiles at concurrency 8 and
    32 are therefore optimistic, and at those levels the single Python event loop that hosts
    every client is itself a bottleneck. Concurrency 1 is the cleanest per-call comparison.
11. MCP versions: the headline MCP arms speak protocol revision 2026-07-28 (stateless) through
    `mcp` 2.3.0's low-level `Server`. Two sensitivity arms widen that: A4l measures the previous
    handshake era (2025-11-25, stateful, SSE) and A4h the high-level `MCPServer` API. The `mcp`
    1.x SDK line and other-language SDKs are not measured.
