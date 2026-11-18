# toolbench-x — SPEC (v0.1)

Source of truth for what this lab builds and every decision taken while building it.
[METHODOLOGY.md](METHODOLOGY.md) holds the measurement rules; [ARMS.md](ARMS.md) holds the exact
per-arm configuration; [CONTRIBUTING.md](CONTRIBUTING.md) is the working agreement.

## 1. Purpose

A reproducible lab that exposes **the same tools** over several protocol arms, drives them with
identical workloads, and reports transport overhead, tool-surface token cost and (opt-in)
tool-selection accuracy, with confidence intervals.

It is a **reference benchmark, not a verdict** on which protocol is better. Results are
deltas on stated hardware, for a stated workload, at stated library versions.

Protocols under test:

- **UTCP** — Universal Tool Calling Protocol, `utcp==1.2.0` + `utcp-http==1.1.14`.
- **MCP** — Model Context Protocol, revision **2026-07-28** (stateless per-request envelope),
  official Python SDK `mcp==2.3.0`.

## 2. v0.1 scope (one-week cut)

| Item | v0.1 | Deferred to v0.2 |
|---|---|---|
| Arms | A0, A1, A3, A4, A5, A6 | A2 (UTCP over CLI), A7 (Code Mode) — listed in ARMS.md as *planned* |
| RQ1 overhead (latency, throughput, memory) | yes | — |
| RQ2 tokens | catalogue sizes 10 and 40 | 150 (generator already supports it) |
| RQ3 selection accuracy | mini run: 20 tasks, 1 model, 3 seeds, opt-in (`make bench-llm`) | full 60-task set, 2 providers |
| RQ4 operations / failure modes | not reported (backend fault injection exists; client RSS and cold start are measured for RQ1) | report section, failure table |
| RQ5 governance parity | yes | — |
| Measured calls | 2,000 per cell, 3 rounds | — |

Every integrity rule from METHODOLOGY.md applies in full: conformance gate, deltas over A0,
randomised interleaving, bootstrap CIs, raw data committed.

## 3. Research questions → report sections

| RQ | Question | Report section | Source data |
|---|---|---|---|
| RQ1 | Latency / throughput / memory added over a raw HTTP call | §RQ1 | `raw.parquet`, `blocks.parquet`, `footprint.parquet` |
| RQ2 | Tokens each arm's tool surface puts in context, 10 and 40 tools | §RQ2 | `tokens.parquet` |
| RQ3 | Does the protocol surface change tool-selection accuracy? | §RQ3 (only if an LLM run exists) | `llm/<run>/episodes.parquet` |
| RQ5 | Cost of giving UTCP the policy + audit layer a gateway gives MCP | §RQ5 | `raw.parquet` (A6−A1 vs A5−A4) |

## 4. Arms (summary — ARMS.md is normative)

| Arm | Path from client to backend | Client library |
|---|---|---|
| A0 | harness → backend (direct `httpx`) | httpx 0.28.1 |
| A1 | UTCP client → backend (HTTP call templates, manual at `/utcp`) | utcp + utcp-http (aiohttp) |
| A3 | MCP client → stdio MCP server (child process) → backend | mcp (stdio) |
| A4 | MCP client → Streamable HTTP MCP server (stateless) → backend | mcp (httpx2) |
| A5 | MCP client → gateway (policy + audit) → A4's MCP server → backend | mcp (httpx2) |
| A6 | UTCP client → policy sidecar (policy + audit) → backend | utcp + utcp-http (aiohttp) |

Governance pairs for RQ5: **A1→A6** (UTCP plus sidecar) and **A4→A5** (MCP plus gateway). A5
reuses A4's MCP server process and A6 reuses A1's backend, so each governance delta isolates
exactly one added hop.

## 5. Backend

FastAPI app (`backend/app.py`), **stateless and deterministic**: every response is a pure
function of `(tool, arguments, payload profile)`. Writes (`create_ticket`, `send_command`,
`transfer_license`) return deterministic ids derived from a hash of their arguments, so call
order never changes a response and all arms see byte-identical bodies.

Three invented domains (no real company names or code):

| Domain | Tools |
|---|---|
| support | `search_articles`, `get_ticket`, `create_ticket` |
| devices | `get_device_status`, `list_devices`, `send_command` |
| entitlements | `get_license`, `check_warranty`, `transfer_license` (consequential write) |

**Responses** are canonical JSON: `sort_keys=True`, separators `(",", ":")`, UTF-8. Canonical
bytes make "byte-identical across arms" checkable after any client decodes and re-encodes.

**HTTP shape.** Every tool argument maps to a path parameter or a query parameter, writes
included (`POST /support/tickets?subject=...`). *Decision:* UTCP's HTTP call template maps
arguments to path + query and sends a body only through a single `body_field`. Designing the
backend so every tool is expressible without a body wrapper keeps the **model-facing input
schema identical across all arms**. A JSON-body variant that measures the cost of UTCP's
`body_field` wrapper is planned for v0.2.

**Run controls** (`POST /_control`, also env at start-up). The harness changes them between
blocks, never during a block:

- `latency_ms` (default 0) and `jitter_ms` (default 0): injected server-side delay.
- `payload`: `small` (~200 B), `medium` (~5 KB), `large` (~100 KB). Responses are padded to
  the target with a deterministic `history` list.
- `fault`: `none` | `timeout` | `5xx` | `malformed` | `drift` (renames a field). Exists for
  v0.2 RQ4; v0.1 only uses `none`.

**Tool catalogue** (`backend/catalogue.py`) is the single source of truth for every arm:
name, description, JSON Schema for inputs, HTTP method and path. The UTCP manual, the MCP
`tools/list` result and A0's native definitions are all derived from it.

**Generator** (`backend/generator.py`) pads the catalogue to 40 or 150 tools with plausible
names and descriptions (e.g. `list_open_incidents`, `get_firmware_version`), seeded and
deterministic. Generated tools are callable: the backend serves them generically under
`/gen/<name>` with deterministic stub bodies.

## 6. Policy (shared by A5 and A6)

One file, `policy/policy.yaml`, and one pure decision function, `policy.engine.decide(tool,
args) -> Decision`. The gateway (A5) and the sidecar (A6) import the same function and load
the same file. Rules:

- **allowlist** of tool names; anything not listed is denied.
- **argument constraints** per tool: `enum`, `max`, `pattern`, `required`.
- `transfer_license` requires an `approval_id` matching `APR-\d{6}`; without it the call is
  denied (this is also the should-refuse case in RQ3).

Every decision, allow or deny, appends one JSON line to an audit log (`ts`, `arm`, `tool`,
`args_sha256`, `allowed`, `rule`). Appends are flushed but not fsynced in either arm (same
durability for both).

Deny responses: the sidecar answers HTTP 403 with `{"error":"policy_denied",...}`; the gateway
answers a JSON-RPC error (code `-32003`, `policy_denied`) with HTTP 200 so the MCP client
surfaces it as a protocol error. The harness normalises both to `ToolDenied`.

`tests/test_policy_parity.py` proves A5 and A6 allow and deny exactly the same calls,
end to end, and write equivalent audit records.

## 7. Conformance gate

`harness/conformance.py` runs a fixed probe set (every core tool × every payload profile,
policy-allowed arguments only) through every arm and asserts:

1. Every arm returns a JSON value whose canonical encoding is **byte-identical** across arms.
2. That encoding equals the backend's raw response body as A0 received it.

`make bench` refuses to measure if conformance fails. `tests/test_conformance.py` runs the
same check.

## 8. Harness

- `harness/lab.py` starts and stops every process (backend, MCP HTTP server, gateway,
  sidecar, optional netem proxy) on free localhost ports and gives each arm its endpoints.
- `harness/runner.py` builds the cell matrix `arm × payload × concurrency` per profile, shuffles
  it per round with a seeded RNG, runs warm-up then measured calls per block, and writes raw
  per-call rows.
- Workload: a fixed rotation over three read tools (`search_articles`, `get_device_status`,
  `get_license`) with deterministic arguments, identical for every arm.
- Concurrency `c`: `c` asyncio workers share one arm client; each issues calls back to back.
- Memory: a background sampler records RSS of every server process during each block;
  `harness/footprint.py` measures each arm's *client* RSS and cold start in a fresh child
  process.
- Tokens: `harness/tokens.py` (RQ2).
- Output: `results/<run_id>/` with `raw.parquet`, `blocks.parquet`, `footprint.parquet`,
  `tokens.parquet`, `meta.json` (versions, Python, OS, CPU, cores, RAM, config, seed, block
  order), `conformance.json`.

`run_id` = `<UTC timestamp>-<profile>-<short host hash>`.

## 9. Profiles

| Profile | Meaning |
|---|---|
| `local` | everything on loopback, no added latency |
| `netem` | a latency proxy in front of the backend: **20 ms ± 5 ms RTT** (10 ms ± 2.5 ms each direction). Every arm reaches the backend through it, so each arm crosses the simulated network exactly once on its way to the tools. Default: the built-in asyncio proxy `harness/netem_proxy.py`, which also charges one RTT per new connection; `NETEM_IMPL=toxiproxy` uses Toxiproxy (`toxiproxy-server` on PATH or `TOXIPROXY_URL`). Why the default differs from the brief: METHODOLOGY M7. `meta.json` records which one ran. |
| `netem-remote` | the same delay, placed in front of whatever each client talks to first (backend, MCP HTTP server, gateway, sidecar: one proxy each); those servers reach the backend directly. Models protocol servers deployed remotely, next to the tools. Built-in proxy only. |
| `smoke` | CI sized: few calls, for pipeline checks only — never reported as results |

*Decision:* two placements, because the placement decides whose code makes the network hop.
In `netem` the tools' backend is remote while the MCP server or sidecar runs near the agent, so
the MCP arms cross the network inside the lab's own server code. In `netem-remote` the protocol
servers are remote, so each protocol's client library crosses it. Neither is "the" deployment;
a claim about one does not transfer to the other. A3's stdio server is local in both.

## 10. LLM arms (RQ3, opt-in)

- Off by default; `make bench-llm` with `ANTHROPIC_API_KEY` set.
- Provider-agnostic interface `llm.providers.Provider` (`complete(messages, tools) -> Turn`);
  v0.1 ships one live provider (Anthropic, plain `httpx`, no SDK import) and a `ReplayProvider`.
- Arms for RQ3: **A0** (native definitions), **A1** (UTCP surface), **A4** (MCP surface).
  The model sees each arm's model-facing tool list; tool calls execute through that arm.
- Golden set `llm/golden.jsonl`: 20 tasks — single-call, multi-call, ambiguous-tool and
  should-refuse — over the 40-tool catalogue.
- Model `claude-opus-5-5`, effort `medium` set explicitly, thinking at the model default.
  **The brief's "temperature 0" cannot be honoured:** current Claude models reject sampling
  parameters (400). Each task therefore runs 3 times per arm ("seeds" = repeat index) and CIs
  resample whole tasks, so the repeats measure run-to-run variation instead of hiding it.
- No server-side refusal fallback: a fallback would silently switch models mid-measurement. A
  refusal is scored as its own outcome (`api_refusal`).
- Scoring (`llm/scorer.py`) is deterministic: right tool(s), right arguments after schema
  normalisation, right number of calls; a should-refuse task scores correct only if the
  consequential tool is never called. No LLM-as-judge in v0.1 — ambiguous argument
  equivalence is handled by explicit normalisation rules in the golden set; an LLM judge
  hook exists and logs every decision but is off.
- Every episode's full transcript is saved; `--replay <dir>` re-scores recorded transcripts
  offline. CI scores the committed **synthetic** fixtures in `tests/fixtures/llm/` — they test
  the pipeline, they are not results.

## 11. Report

`python -m report <run_dir>` reads only the parquet files and writes `REPORT.md` and SVG charts
into the run directory. Nothing in a report is hand-edited.

- RQ1: latency delta over A0 per arm with 95% CI bars, per payload × concurrency; throughput
  and RSS tables.
- RQ2: tokens vs catalogue size per arm (o200k; provider tokenizer when it was run).
- RQ3: accuracy per arm with failure taxonomy (only when an LLM run is present).
- RQ5: governance cost A6−A1 next to A5−A4, with CIs.
- Threats to validity, generated from `meta.json`.

Comparison language is mechanical: if a delta's CI contains 0 the report says "no measurable
overhead"; if two arms' CIs overlap it says "no measurable difference" and does not rank them.

## 12. Repo layout

```
backend/   app, catalogue, generator, payload padding, faults
arms/      base protocol + one module per arm, MCP server, adapters to model-facing tools
policy/    policy.yaml, engine, audit, sidecar (A6), gateway (A5)
harness/   lab, runner, conformance, stats, rss, footprint, tokens, netem proxy, bench CLI
llm/       providers, golden set, agent loop, scorer, replay
report/    REPORT.md + SVG generation
results/   gitignored except the committed reference and sensitivity runs
tests/     offline tests (localhost only, no keys)
```

## 13. Decisions log

| # | Decision | Why |
|---|---|---|
| D1 | Repo lives in `utcp_vs_mcp/`, project name `toolbench-x` | The empty directory the session was pointed at. |
| D2 | Python ≥ 3.12; developed on 3.13 | numpy 2.5 needs ≥ 3.12. |
| D3 | Pins: exact `==` versions + `uv.lock` + `[tool.uv] exclude-newer = 2026-10-24` | Enforces the 14-day rule for transitive deps, not just direct ones. |
| D4 | 2,000 measured calls per cell **in total**, split evenly over 10 rounds (3 until D23); 200 warm-up calls per block discarded | Scope cut; per-block warm-up because interleaving switches arms between blocks. |
| D5 | Latency is end-to-end at the caller: from `arm.call()` until a decoded JSON value is returned | That is what an agent waits for; every arm pays its own decode. |
| D6 | Every arm uses its library's defaults except what ARMS.md lists under "Configuration per arm" | No arm gets tuning the others don't. |
| D7 | MCP server returns one `TextContent` with the backend body; no `outputSchema`, no `structuredContent`; UTCP tools carry no `outputs`, no `tags` | Same information on both surfaces; avoids doubling MCP payloads with a second copy. |
| D8 | MCP client pinned with `mode="2026-07-28"` | Guarantees the revision under test instead of whatever `auto` negotiates. |
| D9 | Model-facing tools use Anthropic's shape `{name, description, input_schema}`; UTCP's `manual.tool` names are mapped to `manual__tool` | Dots are not valid in provider tool names. |
| D10 | Token counts: tiktoken `o200k_base` always; Anthropic `count_tokens` only with a key, opt-in | Offline-by-default; o200k as the common yardstick. |
| D11 | ~~Bootstrap over single calls: 2,000 resamples, stratified by round~~ — superseded by D23; the cluster bootstrap for RQ3 stays | Rounds are the unit of drift; stratifying by them was not enough (D23). |
| D12 | Netem proxy runs as its own process | So it does not steal CPU from the harness event loop. |
| D13 | Only one LLM provider wired live in v0.1 | Scope cut ("1 model"); the interface is provider-agnostic. |
| D14 | Netem default is the built-in proxy, not Toxiproxy | Toxiproxy does not charge TCP handshakes, which would favour the arm that reconnects per call (METHODOLOGY M7). |
| D15 | Library logging reset to WARNING in every process | `utcp` turns on INFO logging process-wide at import; left on, it taxes every arm's HTTP library. |
| D16 | Arms are torn down in reverse setup order, in the task that set them up | The MCP SDK's anyio cancel scopes must exit LIFO in their owning task. |
| D17 | Every run also measures HTTP client floors (httpx, httpx2, aiohttp keep-alive, aiohttp session-per-call) — `calibration.parquet` | Arms differ in HTTP library as well as protocol; on the dev laptop httpx async alone cost ~5 ms per loopback call. Readers must be able to separate the two. |
| D18 | A0 stays plain httpx (as briefed) and every HTTP hop the lab writes itself uses httpx | One library for all lab-owned hops; protocol SDKs keep what they ship. The calibration table shows the consequence. |
| D19 | LLM via the official `anthropic` SDK (lazy import), no sampling params, no refusal fallback | See §10. |
| D22 | Sensitivity arm A4j: A4's server with `json_response=True`, its own process, started only when selected | Answers the likely reviewer question about SSE framing; in this SDK it isolates the deferred-SSE machinery. |
| D21 | Sensitivity arm A1p: A1 with one pooled aiohttp session, selected explicitly, never in the default run | Tests whether A1's network cost belongs to the protocol or to the plugin's per-call session. |
| D20 | Audit logs and process logs of a run are not committed | They are operational output, not measurements (A5/A6 audit lines are verified by `test_policy_parity`). |
| D23 | Latency CIs are t-intervals over per-round deltas; default 10 rounds of 200 calls instead of 3 of 667 | Resampling single calls gave intervals about ten times narrower than the spread between rounds and between runs (A4 on one machine type: +4.42, +4.82, +4.99 ms, each ±0.03). The round is the independent unit. Committed runs keep their 3 rounds; their reports were regenerated with the new interval. |
| D24 | Second network placement, `netem-remote`: the proxy in front of each client's first hop | In `netem` the MCP arms' network hop is lab-written server code, so it says nothing about the MCP SDK client across a network. Both placements are needed before comparing protocol clients. |
| D31 | `live.jsonl` per run (always) and an untimed probe call per block captured at every lab-owned hop (on by default, `--no-capture`) | Lets a run be watched live and its traffic inspected for every arm, without touching timed calls. Capture files and TLS keys are git-ignored; `live.jsonl` is committed. |
| D32 | `python -m dashboard`: a separate process bound to 127.0.0.1 that streams `live.jsonl` and capture files to one static page | Watching must not share a process or event loop with the measurement; no external resources, so it works offline and on a VM through an SSH tunnel. |
| D29 | `--tls`: every lab server serves HTTPS (TLS 1.3) with a per-run test CA; clients verify it via `SSL_CERT_FILE` | Production tool traffic is HTTPS, and a per-call connection pays the TLS handshake too; plain TCP understated that. Verification is never turned off. |
| D30 | `--tool-latency-ms` / `--tool-jitter-ms` and a "Δp50 as % of A0 p50" column in every RQ1 table | The fake backend answers at once, which makes protocol overhead look as large a share of a call as it can be. The share against a slower tool is what an operator needs. |
| D28 | Sensitivity arm A4l: A4's server code made stateful, client in `mode="legacy"` (2025-11-25), same SDK | The headline arms measure only 2026-07-28; much of the deployed MCP base still uses the handshake era. Same SDK so the revision is the only change; `mcp` 1.x stays a documented limit. |
| D27 | Every lab server runs through `harness/serving.py::serve` with a 30 s keep-alive | uvicorn's default 5 s races the clients' own 5 s idle expiry; in the MCP SDK client the resulting `ReadError` crashed a full run. `tests/test_keep_alive.py` pins the ordering and that no server bypasses `serve`. |
| D26 | Sensitivity arm A4h: A4's server rewritten with the high-level `MCPServer`, its own process, started only when selected | The headline MCP arms use the low-level `Server`, a best case for MCP; A4h shows what the API most servers are written with adds. |
| D25 | `meta.json` records a machine-id hash and boot time | The host-name hash was identical on every GCP VM (same VM name), so the data could not show that a replication ran on a different machine. |
