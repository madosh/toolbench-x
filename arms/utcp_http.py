"""A1 / A6 — UTCP over HTTP call templates (A6 points the same client at the policy sidecar)."""

from typing import Any

import aiohttp
import httpx
from utcp.utcp_client import UtcpClient

from arms.adapters import UTCP_MANUAL_NAME, model_tool, provider_safe
from arms.base import Endpoints, Surface, ToolDenied, ToolFailed


class UtcpHttpArm:
    def __init__(self, name: str, manual_url: str) -> None:
        self.name = name
        self._manual_url = manual_url
        self._client: UtcpClient | None = None

    async def setup(self) -> None:
        self._client = await UtcpClient.create(
            config={
                "manual_call_templates": [
                    {
                        "name": UTCP_MANUAL_NAME,
                        "call_template_type": "http",
                        "http_method": "GET",
                        "url": self._manual_url,
                    }
                ]
            }
        )
        if not await self._client.config.tool_repository.get_tools():
            raise ToolFailed(f"{self.name}: UTCP manual at {self._manual_url} registered no tools")

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        assert self._client is not None, "setup() not called"
        try:
            return await self._client.call_tool(f"{UTCP_MANUAL_NAME}.{tool}", args)
        except aiohttp.ClientResponseError as exc:
            if exc.status == 403:
                raise ToolDenied(f"{tool}: {exc.message}") from exc
            raise ToolFailed(f"{tool}: HTTP {exc.status}") from exc

    async def surface(self) -> Surface:
        assert self._client is not None, "setup() not called"
        async with httpx.AsyncClient() as http:
            discovery = (await http.get(self._manual_url)).text
        tools = await self._client.config.tool_repository.get_tools()
        model_tools = [
            model_tool(
                provider_safe(t.name),
                t.description,
                t.inputs.model_dump(by_alias=True, exclude_none=True),
            )
            for t in tools
        ]
        return Surface(discovery=discovery, model_tools=model_tools)

    async def teardown(self) -> None:
        if self._client is not None:
            await self._client.close()

    def server_pids(self) -> dict[str, int]:
        return {}


class PooledUtcpHttpArm(UtcpHttpArm):
    """A1p — A1 with a pooled HTTP protocol installed on this client only (sensitivity arm).

    A UTCP user would register the pooled protocol process-wide with
    `register_communication_protocol_factory("http", ...)`. Here A1 and A6 share the harness
    process, so the protocol is adopted by this one client instead, through the same
    per-client mechanism the UTCP client uses for factory-registered protocols.
    """

    async def setup(self) -> None:
        from arms.utcp_pooled_protocol import PooledHttpCommunicationProtocol

        await super().setup()
        assert self._client is not None
        self._client._adopt("http", PooledHttpCommunicationProtocol)  # noqa: SLF001 - see docstring


def a1(endpoints: Endpoints) -> UtcpHttpArm:
    return UtcpHttpArm("A1", endpoints.backend_url.rstrip("/") + "/utcp")


def a1p(endpoints: Endpoints) -> UtcpHttpArm:
    return PooledUtcpHttpArm("A1p", endpoints.backend_url.rstrip("/") + "/utcp")


def a1n(endpoints: Endpoints) -> UtcpHttpArm:
    """A1 through an nginx reverse proxy (sensitivity arm; needs Lab(nginx=True))."""
    if not endpoints.nginx_url:
        raise ValueError("A1n needs a lab started with nginx=True")
    return UtcpHttpArm("A1n", endpoints.nginx_url.rstrip("/") + "/utcp")


def a6(endpoints: Endpoints) -> UtcpHttpArm:
    return UtcpHttpArm("A6", endpoints.sidecar_url.rstrip("/") + "/utcp")
