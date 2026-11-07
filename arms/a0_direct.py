"""A0 — baseline: a direct httpx call to the backend, no protocol."""

from typing import Any

import httpx

from arms.adapters import native_tools
from arms.base import Endpoints, Surface, ToolFailed
from backend.catalogue import by_name
from backend.http_shape import build_request


class DirectArm:
    name = "A0"

    def __init__(self, endpoints: Endpoints) -> None:
        self._ep = endpoints
        self._specs = by_name(endpoints.catalogue_size)
        self._client: httpx.AsyncClient | None = None

    async def setup(self) -> None:
        self._client = httpx.AsyncClient(base_url=self._ep.backend_url, timeout=60.0)

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        assert self._client is not None, "setup() not called"
        req = build_request(self._specs[tool], args)
        resp = await self._client.request(req.method, req.path, params=req.query)
        if resp.status_code >= 400:
            raise ToolFailed(f"{tool}: HTTP {resp.status_code}")
        return resp.json()

    async def raw(self, tool: str, args: dict[str, Any]) -> bytes:
        """The backend's response body exactly as received (conformance reference)."""
        assert self._client is not None, "setup() not called"
        req = build_request(self._specs[tool], args)
        resp = await self._client.request(req.method, req.path, params=req.query)
        return resp.content

    async def surface(self) -> Surface:
        return Surface(discovery="", model_tools=native_tools(self._ep.catalogue_size))

    async def teardown(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    def server_pids(self) -> dict[str, int]:
        return {}
