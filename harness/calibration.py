"""HTTP client floors (not arms): the same GET through each HTTP library the arms use.

Arms differ in HTTP client library as well as in protocol — A0 uses httpx, utcp-http uses
aiohttp with a new session per call, the MCP SDK uses httpx2. This table lets a reader
separate client-library cost from protocol cost. It is context for RQ1, never an arm.
"""

import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

import aiohttp
import httpx
import httpx2

from harness.runner import WORKLOAD

Call = Callable[[], Awaitable[Any]]
_TOOL_PATH = "/entitlements/licenses/" + WORKLOAD[2][1]["license_key"]


async def _clients(stack: AsyncExitStack, url: str) -> dict[str, Call]:
    hx = await stack.enter_async_context(httpx.AsyncClient())
    hx2 = await stack.enter_async_context(httpx2.AsyncClient())
    aio = await stack.enter_async_context(aiohttp.ClientSession())

    async def aio_keepalive() -> Any:
        async with aio.get(url) as r:
            return await r.read()

    async def aio_fresh() -> Any:
        async with aiohttp.ClientSession() as s, s.get(url) as r:
            return await r.read()

    return {
        "httpx keep-alive (A0, servers)": lambda: hx.get(url),
        "httpx2 keep-alive (MCP SDK)": lambda: hx2.get(url),
        "aiohttp keep-alive": aio_keepalive,
        "aiohttp session per call (utcp-http)": aio_fresh,
    }


async def run(backend_url: str, n: int, warmup: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    async with AsyncExitStack() as stack:
        for client, call in (await _clients(stack, backend_url + _TOOL_PATH)).items():
            for _ in range(warmup):
                await call()
            for seq in range(n):
                t0 = time.perf_counter_ns()
                await call()
                rows.append({"client": client, "seq": seq, "latency_ns": time.perf_counter_ns() - t0})
    return rows
