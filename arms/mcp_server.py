"""The MCP server behind A3 (stdio) and A4/A5 (Streamable HTTP, stateless).

Built on the SDK's low-level `Server`. `tools/list` mirrors the catalogue; `tools/call`
forwards to the backend and returns its body as a single TextContent (ARMS.md, SPEC D7).

    python -m arms.mcp_server --stdio --backend http://127.0.0.1:8100 --size 10
    python -m arms.mcp_server --http --port 8200 --backend http://127.0.0.1:8100 --size 10
"""

import argparse
from typing import Any

import anyio
import httpx
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from backend.catalogue import catalogue
from backend.http_shape import build_request


def mcp_tools(size: int) -> list[types.Tool]:
    return [types.Tool(name=s.name, description=s.description, input_schema=s.input_schema) for s in catalogue(size)]


def build_server(backend_url: str, size: int) -> Server[Any]:
    specs = {s.name: s for s in catalogue(size)}
    tools = mcp_tools(size)
    # One keep-alive client per server process, created lazily inside the running loop.
    holder: dict[str, httpx.AsyncClient] = {}

    def http() -> httpx.AsyncClient:
        if "c" not in holder:
            holder["c"] = httpx.AsyncClient(base_url=backend_url, timeout=60.0)
        return holder["c"]

    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        spec = specs.get(params.name)
        if spec is None:
            return _error(f"unknown tool {params.name!r}")
        req = build_request(spec, dict(params.arguments or {}))
        resp = await http().request(req.method, req.path, params=req.query)
        content = [types.TextContent(type="text", text=resp.text)]
        return types.CallToolResult(content=content, is_error=resp.status_code >= 400)

    return Server("toolbench-x", version="0.1.0", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], is_error=True)


async def _run_stdio(server: Server[Any]) -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x MCP server")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stdio", action="store_true")
    mode.add_argument("--http", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--backend", required=True)
    parser.add_argument("--size", type=int, default=10)
    parser.add_argument(
        "--json-response", action="store_true", help="plain JSON responses instead of SSE (sensitivity arm A4j only)"
    )
    parser.add_argument(
        "--stateful", action="store_true", help="session-based server for handshake-era clients (sensitivity arm A4l)"
    )
    args = parser.parse_args()

    server = build_server(args.backend, args.size)
    if args.stdio:
        anyio.run(_run_stdio, server)
        return
    from harness.serving import mcp_transport_security, serve

    app = server.streamable_http_app(
        stateless_http=not args.stateful, json_response=args.json_response, transport_security=mcp_transport_security()
    )
    serve(app, args.port)


if __name__ == "__main__":
    main()
