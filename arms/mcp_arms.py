"""A3 / A4 / A5 — MCP clients (stdio, Streamable HTTP direct, Streamable HTTP via gateway)."""

import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import psutil
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError

from arms.adapters import model_tool
from arms.base import Endpoints, Surface, ToolDenied, ToolFailed
from policy.proxy_common import POLICY_DENIED_CODE

MCP_REVISION = "2026-07-28"
REPO_ROOT = Path(__file__).resolve().parent.parent


class McpArm:
    def __init__(self, name: str, target: str | StdioServerParameters, mode: str = MCP_REVISION) -> None:
        self.name = name
        self._target = target
        self._mode = mode
        self._stack: AsyncExitStack | None = None
        self._client: Client | None = None
        self._pids: dict[str, int] = {}

    async def setup(self) -> None:
        before = {p.pid for p in psutil.Process().children()}
        self._stack = AsyncExitStack()
        self._client = await self._stack.enter_async_context(Client(self._target, mode=self._mode))
        # 2026-07-28 servers reject calls to tools this client has not listed (HEADER_MISMATCH).
        # A4l (legacy) does not need the listing; it does it too so setup is the same for every arm.
        await self._client.list_tools()
        spawned = [p for p in psutil.Process().children() if p.pid not in before]
        if spawned:
            self._pids = {"mcp_stdio": spawned[-1].pid}

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        assert self._client is not None, "setup() not called"
        try:
            result = await self._client.call_tool(tool, args)
        except MCPError as exc:
            if exc.code == POLICY_DENIED_CODE:
                raise ToolDenied(f"{tool}: {exc.error.message}") from exc
            raise ToolFailed(f"{tool}: MCP error {exc.code}") from exc
        if result.is_error:
            raise ToolFailed(f"{tool}: tool returned isError")
        if result.structured_content is not None:  # A4h: MCPServer sends the result as structured data too
            return result.structured_content
        return json.loads(result.content[0].text)

    async def surface(self) -> Surface:
        assert self._client is not None, "setup() not called"
        listing = await self._client.list_tools(cache_mode="refresh")
        discovery = listing.model_dump_json(by_alias=True, exclude_none=True)
        tools = [model_tool(t.name, t.description or "", t.input_schema) for t in listing.tools]
        return Surface(discovery=discovery, model_tools=tools)

    async def teardown(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()

    def server_pids(self) -> dict[str, int]:
        return dict(self._pids)


def stdio_params(endpoints: Endpoints) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "arms.mcp_server",
            "--stdio",
            "--backend",
            endpoints.backend_url,
            "--size",
            str(endpoints.catalogue_size),
        ],
        env={**os.environ, **endpoints.env},
        cwd=str(REPO_ROOT),
    )


def a3(endpoints: Endpoints) -> McpArm:
    return McpArm("A3", stdio_params(endpoints))


def a4(endpoints: Endpoints) -> McpArm:
    return McpArm("A4", endpoints.mcp_url)


def a4j(endpoints: Endpoints) -> McpArm:
    """A4 with the server's json_response=True (sensitivity arm; needs Lab(json_mcp=True))."""
    if not endpoints.mcp_json_url:
        raise ValueError("A4j needs a lab started with json_mcp=True")
    return McpArm("A4j", endpoints.mcp_json_url)


def a4h(endpoints: Endpoints) -> McpArm:
    """A4 with its server written against the high-level MCPServer (sensitivity arm; needs Lab(hl_mcp=True))."""
    if not endpoints.mcp_hl_url:
        raise ValueError("A4h needs a lab started with hl_mcp=True")
    return McpArm("A4h", endpoints.mcp_hl_url)


def a4l(endpoints: Endpoints) -> McpArm:
    """A4 on the handshake-era protocol: `initialize`, a stateful session, SSE responses
    (sensitivity arm; needs Lab(legacy_mcp=True))."""
    if not endpoints.mcp_legacy_url:
        raise ValueError("A4l needs a lab started with legacy_mcp=True")
    return McpArm("A4l", endpoints.mcp_legacy_url, mode="legacy")


def a4n(endpoints: Endpoints) -> McpArm:
    """A4 through an nginx reverse proxy (sensitivity arm; needs Lab(nginx=True))."""
    if not endpoints.nginx_url:
        raise ValueError("A4n needs a lab started with nginx=True")
    return McpArm("A4n", endpoints.nginx_url.rstrip("/") + "/mcp")


def a5(endpoints: Endpoints) -> McpArm:
    return McpArm("A5", endpoints.gateway_url)
