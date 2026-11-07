"""Bits shared by the gateway (A5) and the sidecar (A6) so they stay the same shape."""

import argparse
from pathlib import Path

import httpx

POLICY_DENIED_CODE = -32003  # JSON-RPC error code the gateway uses for a policy denial

HOP_BY_HOP = frozenset({"host", "content-length", "connection", "keep-alive", "transfer-encoding", "te", "upgrade"})


def forward_headers(headers: dict[str, str] | httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in HOP_BY_HOP}


class Upstream:
    """One keep-alive client per proxy process, created inside the running event loop."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0)
        return self._client


def proxy_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--policy", type=Path, default=None)
    parser.add_argument("--size", type=int, default=10)
    return parser.parse_args()
