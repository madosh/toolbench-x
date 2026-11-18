"""How many TCP connections each client opens per call, counted at a proxy in front of the
server it talks to. No timing involved, so it holds on any machine: it is the structural fact
behind the network result (a new connection costs a round trip; a reused one does not)."""

import asyncio
from pathlib import Path

import pytest

from arms.base import Endpoints
from arms.registry import make_arm
from harness.lab import Lab

CALL = ("get_license", {"license_key": "LIC-9QX2-7KDM"})
CALLS = 10


class CountingProxy:
    """A transparent TCP proxy that counts accepted connections."""

    def __init__(self, target_url: str) -> None:
        self._target_port = int(target_url.split(":")[2].split("/")[0])
        self.connections = 0
        self._server: asyncio.Server | None = None

    async def __aenter__(self) -> "CountingProxy":
        self._server = await asyncio.start_server(self._on_connect, "127.0.0.1", 0)
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()

    @property
    def url(self) -> str:
        assert self._server is not None
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def _on_connect(self, client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        self.connections += 1
        up_r, up_w = await asyncio.open_connection("127.0.0.1", self._target_port)
        await asyncio.gather(self._pipe(client_r, up_w), self._pipe(up_r, client_w))

    @staticmethod
    async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()


async def _new_connections(arm_name: str, endpoints: Endpoints, proxy: CountingProxy) -> int:
    """Connections opened by `CALLS` calls, after setup and two warm-up calls."""
    arm = make_arm(arm_name, endpoints)
    await arm.setup()
    try:
        for _ in range(2):
            await arm.call(*CALL)
        before = proxy.connections
        for _ in range(CALLS):
            await arm.call(*CALL)
        return proxy.connections - before
    finally:
        await arm.teardown()


@pytest.mark.parametrize(("arm", "expected"), [("A0", 0), ("A1", CALLS), ("A1p", 0)])
async def test_clients_that_call_the_backend_directly(lab: Lab, arm: str, expected: int) -> None:
    """Stock utcp-http opens a connection for every call; plain httpx and pooled UTCP reuse one."""
    async with CountingProxy(lab.endpoints.backend_url) as proxy:
        endpoints = Endpoints(backend_url=proxy.url, catalogue_size=lab.size)
        assert await _new_connections(arm, endpoints, proxy) == expected


async def test_mcp_client_reuses_its_connection_to_the_server(lab: Lab) -> None:
    async with CountingProxy(lab.endpoints.mcp_url) as proxy:
        endpoints = Endpoints(
            backend_url=lab.endpoints.backend_url, mcp_url=proxy.url + "/mcp", catalogue_size=lab.size
        )
        assert await _new_connections("A4", endpoints, proxy) == 0


async def test_mcp_client_reuses_its_connection_to_the_gateway(lab: Lab) -> None:
    async with CountingProxy(lab.endpoints.gateway_url) as proxy:
        endpoints = Endpoints(
            backend_url=lab.endpoints.backend_url, gateway_url=proxy.url + "/mcp", catalogue_size=lab.size
        )
        assert await _new_connections("A5", endpoints, proxy) == 0


async def test_utcp_client_opens_a_connection_per_call_to_the_sidecar(lab: Lab) -> None:
    async with CountingProxy(lab.endpoints.sidecar_url) as proxy:
        endpoints = Endpoints(backend_url=lab.endpoints.backend_url, sidecar_url=proxy.url, catalogue_size=lab.size)
        assert await _new_connections("A6", endpoints, proxy) == CALLS


async def test_legacy_mcp_client_opens_a_connection_per_call(tmp_path: Path) -> None:
    """A4l, the 2025-11-25 era on mcp 2.3.0: the server answers keep-alive, yet the SDK client
    closes the connection after each SSE response, so every call opens a new one. This is why
    A4l pays an extra round trip per call when the MCP server is remote (netem-remote)."""
    with Lab(tmp_path, size=10, legacy_mcp=True) as legacy_lab:
        async with CountingProxy(legacy_lab.endpoints.mcp_legacy_url) as proxy:
            endpoints = Endpoints(
                backend_url=legacy_lab.endpoints.backend_url,
                mcp_legacy_url=proxy.url + "/mcp",
                catalogue_size=legacy_lab.size,
            )
            assert await _new_connections("A4l", endpoints, proxy) == CALLS
