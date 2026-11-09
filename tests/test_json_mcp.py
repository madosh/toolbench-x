"""A4j: MCP over HTTP with json_response=True returns the same bytes and plain JSON, not SSE."""

from pathlib import Path

import httpx
import pytest

from arms.base import Arm, Endpoints
from arms.registry import make_arm
from harness import conformance
from harness.bench import with_arms
from harness.lab import Lab


async def test_a4j_passes_conformance_and_answers_with_json(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, json_mcp=True) as lab:

        async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
            return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small",))

        report = await with_arms(lab.endpoints, ("A0", "A4", "A4j"), body)
        assert report.ok, report.mismatches

        def content_type(url: str) -> str:
            probe = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            headers = {
                "Accept": "application/json, text/event-stream",
                "Mcp-Protocol-Version": "2026-07-28",
                "Mcp-Method": "tools/list",
            }
            return httpx.post(url, json=probe, headers=headers, timeout=10).headers.get("content-type", "")

        assert content_type(lab.endpoints.mcp_json_url).startswith("application/json")
        # mcp 2.3.0, 2026-07-28 mode: the default (SSE) server only commits to text/event-stream
        # if the handler emits a notification or runs past 15 s; a fast call is answered with
        # plain JSON too. A4 vs A4j therefore measures the deferral machinery, not SSE framing.
        assert content_type(lab.endpoints.mcp_url).startswith("application/json")


def test_a4j_refuses_a_lab_without_the_json_server() -> None:
    with pytest.raises(ValueError, match="json_mcp=True"):
        make_arm("A4j", Endpoints(backend_url="http://127.0.0.1:1"))
