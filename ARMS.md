# Arms — exact configuration

This file is written for UTCP and MCP maintainers to check that each protocol is represented
fairly. If something here misrepresents your protocol, please open an issue: that is the most
useful review this lab can get.

All arms call the same backend (`backend/app.py`) and return the same decoded JSON value for
the same input. `tests/test_conformance.py` proves this before any measurement.

Versions: `utcp==1.2.0`, `utcp-http==1.1.14`, `mcp==2.3.0` (protocol revision 2026-07-28),
`httpx==0.28.1`, `fastapi==0.162.0`, `uvicorn==0.54.0`. The full lock is in `uv.lock`.

## Shared definitions

- **Tool catalogue**: `backend/catalogue.py` — one list of `ToolSpec(name, description,
  input_schema, method, path)`. Every surface below is derived from it, so names,
  descriptions and input schemas are identical across protocols.
- **Measured call**: `await arm.call(tool, args)`, from the call until a decoded JSON value is
  returned.
- **Workload**: rotation of `search_articles`, `get_device_status`, `get_license` with fixed
  arguments.
- **Where the network sits** (METHODOLOGY M7): in `netem` it is in front of the backend, so the
  MCP server, gateway and sidecar are local to the client and the MCP arms' network hop is the
  lab's own server code. In `netem-remote` it is in front of each client's first hop, so the
  UTCP plugin and the MCP SDK client each make the network hop themselves. A claim about a
  protocol's client across a network should come from `netem-remote`.

## A0 — baseline, no protocol

- `httpx.AsyncClient()` with defaults (keep-alive, pool of 100), one per arm instance.
- Builds the request from the catalogue entry (method, path params, query params), returns
  `response.json()`.
- Model-facing surface (RQ2/RQ3): native function definitions generated straight from the
  catalogue — the smallest possible surface.

## A1 — UTCP over HTTP call templates

- The backend serves a UTCP manual at `GET /utcp` (`utcp_version` from the installed `utcp`
  package). Each tool has an `http` call template: `http_method`, `url` with `{param}`
  placeholders for path parameters, `content_type: application/json`, `body_field: null`.
  Remaining arguments are sent as query parameters by the plugin.
- Client: `UtcpClient.create(config={"manual_call_templates": [{"name": "tbx",
  "call_template_type": "http", "http_method": "GET", "url": "<backend>/utcp"}]})`.
  Calls go to `tbx.<tool>`.
- Tools carry `name`, `description`, `inputs`; no `outputs`, no `tags` (see SPEC D7).
- No client-side tuning. Note: `utcp-http` opens a new `aiohttp.ClientSession` per call, so
  there is no connection reuse; this is measured as shipped.

## A1p — UTCP with a pooled HTTP session — **sensitivity arm**

Not part of the default run. It answers one question about A1: across a network, is A1's extra
round trip a property of UTCP or of the `utcp-http` plugin, which opens a new
`aiohttp.ClientSession` per call?

- Identical to A1 (same manual, same client, same call templates), except that its client uses
  `PooledHttpCommunicationProtocol` (`arms/utcp_pooled_protocol.py`) for `http` templates:
  one `aiohttp.ClientSession` kept for the client's lifetime, with a `DummyCookieJar` so no
  state carries between calls. `call_tool` is the upstream method line for line except where
  the session comes from; that file stays under the upstream MPL-2.0 licence.
- A UTCP user would register such a protocol process-wide with
  `register_communication_protocol_factory("http", ...)`. In this harness that would also change
  A1 and A6, so A1p adopts it on its own client through the same per-client mechanism the UTCP
  client uses for factory protocols. `tests/test_pooled_utcp.py` checks A1 stays stock.
- Run it with `python -m harness.bench --profile netem --arms A0,A1,A1p,A4`.

## A4j — MCP Streamable HTTP with `json_response=True` — **sensitivity arm**

Not part of the default run. A4 with one change: its own MCP server process started with
`streamable_http_app(stateless_http=True, json_response=True)`.

What it tests is narrower than "SSE vs JSON". In `mcp` 2.3.0's 2026-07-28 mode the default server
(`json_response=False`) does not commit to `text/event-stream` up front: it runs the handler as a
sibling task and only switches to SSE if the handler emits a notification or runs past 15 s. A
fast tool call is answered with plain `application/json` either way
(`tests/test_json_mcp.py` pins this). So A4 never pays SSE framing in this lab; A4j − A4 measures
the cost of the deferral machinery (the extra task and memory stream). Run it with
`python -m harness.bench --profile local --arms A0,A4,A4j`.

## A4h — MCP Streamable HTTP, server written with `MCPServer` — **sensitivity arm**

Not part of the default run. A3/A4/A5 use the SDK's low-level `Server`, the leanest way through
the SDK and so a best case for MCP. Most real servers use the high-level API instead. A4h is A4
with its server rewritten that way (`arms/mcp_server_hl.py`), in its own process, same
transport settings (`streamable_http_app(stateless_http=True)`, `json_response` default).

- One typed async function per tool, registered with `MCPServer.add_tool(fn, name=..., description=...)`,
  as a developer would write it: `device_id: Annotated[str, Field(description=..., pattern=...)]`,
  enums as `Literal[...]`, bounds as `ge`/`le`, optional arguments with their schema default (or
  `X | None = None`), return type `dict[str, Any]`. The functions are generated from the
  catalogue so every catalogue size has them; `tests/test_hl_mcp.py` checks that each one
  accepts exactly what the catalogue declares.
- What the SDK then does by default, and A4 does not: validates every call's arguments with
  Pydantic before the function runs; publishes an `outputSchema` for each tool; returns the
  result twice, as `structuredContent` and as a JSON `TextContent`.
- The input schema the model sees differs only cosmetically (Pydantic adds `title` keys, and an
  optional enum without default becomes `anyOf [..., null]`); token counts are reported
  separately under "MCP (MCPServer)".
- `MCPServer(log_level="WARNING")`: its default, `INFO`, configures a Rich log handler for the
  process. WARNING matches the logging reset every other arm gets (METHODOLOGY, "Configuration
  per arm").
- Client: identical to A4. The arm reads `structuredContent` when a result carries it (only A4h's
  do), which is how a client consumes structured output; otherwise it decodes the text block.

Run it with `python -m harness.bench --profile local --arms A0,A4,A4h`.

## A4l — MCP Streamable HTTP on the previous protocol era (2025-11-25) — **sensitivity arm**

Not part of the default run. Every other MCP arm speaks 2026-07-28, the stateless revision. Many
deployed servers and clients still speak the handshake era (2024-11-05 to 2025-11-25). A4l
measures that era with the same SDK, `mcp` 2.3.0, so the protocol revision is the only change.

- Server: the same low-level server code as A4 (`arms/mcp_server.py --stateful`), in its own
  process, served by `streamable_http_app(stateless_http=False)`, `json_response` at its
  default. That is the handshake era's default deployment: the server issues an
  `Mcp-Session-Id` at `initialize`, and answers each request as SSE (`text/event-stream`).
- Client: `mcp.Client("<url>/mcp", mode="legacy")`. It sends `initialize`, negotiates
  2025-11-25 (the newest handshake-era revision the SDK offers) and sends the session id on
  every request. Otherwise identical to A4, including one `list_tools()` at setup, which this
  revision does not require.
- The handshake happens once per connection, in setup, so it is not in the per-call numbers. It
  shows in the footprint (cold start) table.
- `tests/test_legacy_mcp.py` pins the negotiated revision, the session id and the SSE response.
- Not covered: the `mcp` 1.x SDK line (it cannot share an environment with 2.3.0), and a gateway
  in front of A4l. A handshake-era gateway has no `Mcp-Name` header and would have to parse every
  body to find the tool name.

Run it with `python -m harness.bench --profile local --arms A0,A4,A4l`.

## A2 — UTCP over CLI call templates — **planned (v0.2)**

Same operations as a local CLI wrapper invoked per call through `utcp-cli`.

## A3 — MCP over stdio

- Server: `python -m arms.mcp_server --stdio`, built on the SDK's low-level
  `mcp.server.lowlevel.Server` with `on_list_tools` / `on_call_tool` handlers. `tools/list`
  returns one `Tool(name, description, inputSchema)` per catalogue entry. `tools/call`
  forwards to the backend with a shared keep-alive `httpx.AsyncClient` and returns
  `CallToolResult(content=[TextContent(text=<backend body>)])`. No `outputSchema`, no
  `structuredContent`, no annotations.
- Client: `mcp.Client(StdioServerParameters(...), mode="2026-07-28")`; `list_tools()` once at
  setup (2026-07-28 requires a listing before calls); the arm decodes
  `json.loads(result.content[0].text)`.

## A4 — MCP over Streamable HTTP, stateless

- Same server code as A3, served by `Server.streamable_http_app(stateless_http=True)` under
  uvicorn at `/mcp`. `json_response` left at its default (`False`). In this SDK version that
  still answers a fast call with plain `application/json`; SSE is only used after a
  notification or 15 s (see A4j).
- Client: `mcp.Client("<url>/mcp", mode="2026-07-28")`, SDK default `httpx2` client. The SDK
  sets `Mcp-Method` and `Mcp-Name` headers on every request.

## A5 — MCP Streamable HTTP behind a gateway

- `policy/gateway.py`: a thin ASGI reverse proxy in front of **A4's server process**.
- Routes on the `Mcp-Method` / `Mcp-Name` headers: for `tools/call` it looks up the tool
  name from `Mcp-Name` (no body parse needed for the allowlist), then parses the JSON-RPC body
  only to check argument constraints. Other methods (e.g. `tools/list`) pass through.
- Applies `policy/policy.yaml` through `policy.engine.decide`, appends one audit line per
  decision, forwards allowed requests upstream with a shared keep-alive `httpx.AsyncClient`
  and returns the response body unchanged (buffered, not streamed — the sidecar does the same).
- The tool *name* check needs no body parse thanks to `Mcp-Name`; the argument checks do.
  The 2026-07-28 revision also defines `Mcp-Param-*` headers (opt-in per argument via an
  `x-mcp-header` schema annotation) that would let a gateway check arguments from headers
  alone. Not used in v0.1 because it changes the tool schema the model sees; a v0.2 variant.
- Denied: HTTP 200 with a JSON-RPC error `{"code": -32003, "message": "policy_denied"}`.
- Client: identical to A4, pointed at the gateway.

## A6 — UTCP over HTTP with a policy sidecar

- `policy/sidecar.py`: an ASGI reverse proxy in front of the backend.
- Serves the backend's UTCP manual at `/utcp` with every call-template URL rewritten to the
  sidecar, so the unmodified UTCP client sends calls through it.
- Identifies the tool from method + path, reads arguments from path + query, applies the same
  `policy.yaml` through the same `decide`, appends the same audit line, forwards allowed
  requests with a shared keep-alive `httpx.AsyncClient`.
- Denied: HTTP 403 `{"error": "policy_denied", ...}`.
- Client: identical to A1, pointed at the sidecar's `/utcp`.

## A1n and A4n — UTCP and MCP behind an nginx gateway — **sensitivity arms**

Not part of the default run. Most production APIs and many MCP servers sit behind a reverse
proxy or API gateway. These two arms ask what that changes. One nginx process (`harness/nginx.py`,
from the system's `nginx`, not a Python dependency) listens on one port next to the tools:

- `location /mcp` → A4's MCP server; `location /` → the backend (UTCP manual and tool routes).
- Configured the way a gateway in front of an API usually is: `proxy_http_version 1.1`,
  `Connection ""` and `keepalive 32` per upstream, so nginx reuses its own upstream connections
  whatever the client does; `proxy_buffering off` on `/mcp`; `access_log off`; one worker.
- `proxy_set_header Host $http_host`: the backend writes the client-facing address into the UTCP
  manual, so UTCP's tool calls come back through nginx, as they would through a real gateway.
- With `--tls` nginx terminates TLS 1.3 with the run's test certificate and speaks verified HTTPS
  to its upstreams.
- Clients are unchanged: A1n is A1 pointed at nginx's `/utcp`, A4n is A4 pointed at nginx's `/mcp`.
- Placement follows the profile like the gateway (A5) and sidecar (A6): in `netem-remote` the
  network sits in front of nginx, which reaches the backend and the MCP server directly.
- nginx's own hop is not captured by the live dashboard; the hops behind it are.

Run it with `python -m harness.bench --profile netem-remote --arms A0,A1,A1n,A4,A4n`. Tests that start
nginx are skipped where it is not installed.

## Across a real network: the tool side on its own machine

Every profile above runs on one machine. `harness/toolside.py` moves the tool side (backend,
MCP servers, gateway, sidecar, nginx) to a second machine, so nothing is simulated:

- On the tool machine, `python -m harness.toolside --public-host <its address> --manifest
  toolside.json [--tls]` starts every server listening on all interfaces and writes a manifest of
  their addresses (and, with `--tls`, the run's CA, whose server certificate covers that address).
- On the agent's machine, `python -m harness.bench --profile local --remote-tools toolside.json
  [--tls] ...` starts only the clients. A3's stdio server stays on the agent's machine, as it must,
  and reaches the backend across the network. This is the `netem-remote` placement with a real
  network in place of the proxy.
- The MCP SDK checks the `Host` header against an allow-list (DNS-rebinding protection). On
  loopback it allows loopback hosts; a server reached at another address must allow that address,
  as any deployed MCP server does, so the lab adds it. The check stays on in both cases.
- Server memory is not sampled in these runs: the servers are on the other machine.

## A7 — Code Mode — **planned (v0.2)**

The agent writes one program chaining calls, run once over UTCP tools and once over MCP tools.

## Model-facing adapters (RQ2, RQ3)

All three adapters emit Anthropic's tool shape `{name, description, input_schema}`:

| Arm | name | description | input_schema |
|---|---|---|---|
| A0 | catalogue name | catalogue | catalogue |
| A1/A6 | `tbx__<tool>` (UTCP `tbx.<tool>`, dot mapped) | UTCP `Tool.description` | UTCP `Tool.inputs` dumped by alias with `None` fields dropped |
| A3/A4/A5 | MCP `Tool.name` | `Tool.description` | `Tool.inputSchema` |

The discovery payload — what the client receives before any adapter runs — is counted
separately: the UTCP manual JSON for A1/A6 and the `tools/list` result JSON for A3/A4/A5.
