"""A4l: the handshake-era protocol (2025-11-25) returns the same results, over a session and SSE."""

from pathlib import Path
from typing import Any

import httpx
import pytest

from arms.base import Arm, Endpoints
from arms.registry import make_arm
from harness import conformance
from harness.bench import with_arms
from harness.lab import Lab

LEGACY_REVISION = "2025-11-25"


async def test_a4l_passes_conformance_on_the_handshake_era_revision(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, legacy_mcp=True) as lab:

        async def body(arms: dict[str, Arm]) -> tuple[conformance.ConformanceReport, Any, Any]:
            report = await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small", "large"))
            legacy = arms["A4l"]._client.protocol_version  # type: ignore[attr-defined]
            modern = arms["A4"]._client.protocol_version  # type: ignore[attr-defined]
            return report, legacy, modern

        report, legacy, modern = await with_arms(lab.endpoints, ("A0", "A4", "A4l"), body)
        assert report.ok, report.mismatches
        assert legacy == LEGACY_REVISION
        assert modern == "2026-07-28"


def test_a4l_server_keeps_a_session_and_answers_with_sse(tmp_path: Path) -> None:
    """What the arm measures: a stateful session and SSE-framed responses, the era's defaults."""
    with Lab(tmp_path, size=10, legacy_mcp=True) as lab:
        url = lab.endpoints.mcp_legacy_url
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": LEGACY_REVISION,
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "0"},
            },
        }
        with httpx.Client(timeout=10) as http:
            first = http.post(url, json=init, headers=headers)
            session = first.headers.get("mcp-session-id")
            assert session, "a stateful server issues a session id"
            in_session = {**headers, "Mcp-Session-Id": session, "Mcp-Protocol-Version": LEGACY_REVISION}
            http.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=in_session)
            call = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "get_license", "arguments": {"license_key": "LIC-9QX2-7KDM"}},
            }
            resp = http.post(url, json=call, headers=in_session)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")


def test_a4l_refuses_a_lab_without_the_legacy_server() -> None:
    with pytest.raises(ValueError, match="legacy_mcp=True"):
        make_arm("A4l", Endpoints(backend_url="http://127.0.0.1:1"))
