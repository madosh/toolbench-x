"""The MCP server behind sensitivity arm A4h: the SDK's high-level `MCPServer`.

A3/A4/A5 use the low-level `Server`, the leanest path through the SDK. Most real servers are
written against the high-level API instead: one typed Python function per tool, from which
`MCPServer` derives the input schema, validates every call's arguments with Pydantic, and,
because the function declares a return type, publishes an `outputSchema` and returns the
result twice (as `structuredContent` and as a JSON `TextContent`). A4h measures that path.

Each tool function is what a developer would write by hand, e.g.

    @server.tool(description=...)
    async def get_device_status(
        device_id: Annotated[str, Field(description="Device id, e.g. DEV-88213.", pattern=r"^DEV-\\d{5}$")],
    ) -> dict[str, Any]:
        ...

It is generated from the catalogue so that every catalogue size gets one, with the same
names, descriptions and constraints as the other arms. `log_level="WARNING"` matches the
logging reset applied to every other arm (METHODOLOGY, "Configuration per arm").

    python -m arms.mcp_server_hl --port 8200 --backend http://127.0.0.1:8100 --size 10
"""

import argparse
import inspect
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from pydantic import Field

from backend.catalogue import ToolSpec, catalogue
from backend.http_shape import build_request

ToolFn = Callable[..., Awaitable[dict[str, Any]]]


def _annotation(prop: dict[str, Any], nullable: bool = False) -> Any:
    """The Python type a developer would write for one JSON-schema property."""
    kind = prop["type"]
    if kind == "string":
        base: Any = Literal[tuple(prop["enum"])] if "enum" in prop else str  # type: ignore[valid-type]
    elif kind == "integer":
        base = int
    else:
        raise ValueError(f"unsupported argument type {kind!r}")
    if nullable:
        base = base | None
    constraints = {
        "description": prop.get("description"),
        "pattern": prop.get("pattern"),
        "ge": prop.get("minimum"),
        "le": prop.get("maximum"),
    }
    return Annotated[base, Field(**{k: v for k, v in constraints.items() if v is not None})]


def _signature(spec: ToolSpec) -> inspect.Signature:
    """Required arguments first, then optional ones with the schema default (or None)."""
    props: dict[str, dict[str, Any]] = spec.input_schema["properties"]
    required = set(spec.input_schema.get("required", []))
    params = []
    for name in sorted(props, key=lambda n: n not in required):
        prop = props[name]
        nullable = name not in required and "default" not in prop
        annotation = _annotation(prop, nullable)
        default: Any = inspect.Parameter.empty if name in required else prop.get("default")
        params.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=annotation))
    return inspect.Signature(params, return_annotation=dict[str, Any])


def tool_function(spec: ToolSpec, http: Callable[[], httpx.AsyncClient]) -> ToolFn:
    """One typed async tool function that forwards to the backend and returns its JSON."""

    async def fn(**kwargs: Any) -> dict[str, Any]:
        args = {k: v for k, v in kwargs.items() if v is not None}
        req = build_request(spec, args)
        resp = await http().request(req.method, req.path, params=req.query)
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result

    fn.__name__ = spec.name
    fn.__qualname__ = spec.name
    fn.__signature__ = _signature(spec)  # type: ignore[attr-defined]
    return fn


def build_server(backend_url: str, size: int) -> MCPServer[Any]:
    # One keep-alive client per server process, created lazily inside the running loop.
    holder: dict[str, httpx.AsyncClient] = {}

    def http() -> httpx.AsyncClient:
        if "c" not in holder:
            holder["c"] = httpx.AsyncClient(base_url=backend_url, timeout=60.0)
        return holder["c"]

    server: MCPServer[Any] = MCPServer("toolbench-x", version="0.1.0", log_level="WARNING")
    for spec in catalogue(size):
        server.add_tool(tool_function(spec, http), name=spec.name, description=spec.description)
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x MCP server, high-level MCPServer (arm A4h)")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--backend", required=True)
    parser.add_argument("--size", type=int, default=10)
    args = parser.parse_args()

    from harness.serving import mcp_transport_security, serve

    app = build_server(args.backend, args.size).streamable_http_app(
        stateless_http=True, transport_security=mcp_transport_security()
    )
    serve(app, args.port)


if __name__ == "__main__":
    main()
