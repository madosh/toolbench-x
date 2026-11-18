"""Capture middleware: records armed requests at a lab server and changes nothing else."""

import json
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from harness.capture import BODY_LIMIT, CONTROL_PATH, CaptureMiddleware
from harness.lab import Lab, NetemConfig

SSE_FRAME = "event: message\ndata: " + "x" * 13_320 + "\n\n"  # 3 frames ≈ 40 000 bytes


def _app(calls: list[str]) -> Starlette:
    async def echo(request: Request) -> Response:
        calls.append(request.url.path)
        body = await request.body()
        return JSONResponse({"path": request.url.path, "body": body.decode() or None})

    async def stream(_: Request) -> StreamingResponse:
        async def frames() -> AsyncIterator[str]:
            for _ in range(3):
                yield SSE_FRAME

        return StreamingResponse(frames(), media_type="text/event-stream")

    return Starlette(
        routes=[Route("/tool", echo, methods=["GET", "POST", "DELETE"]), Route("/stream", stream, methods=["POST"])]
    )


def _client(tmp_path: Path, calls: list[str]) -> TestClient:
    return TestClient(CaptureMiddleware(_app(calls), role="backend", out_file=tmp_path / "backend.jsonl"))


def _records(path: Path, expected: int | None = None) -> list[dict]:
    deadline = time.monotonic() + 3
    while True:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        if expected is None or len(rows) >= expected or time.monotonic() > deadline:
            return rows
        time.sleep(0.05)


def test_unarmed_middleware_records_nothing_and_changes_no_bytes(tmp_path: Path) -> None:
    bare = TestClient(_app([]))
    wrapped = _client(tmp_path, [])
    for i in range(20):
        a, b = bare.post("/tool", content=f"req {i}"), wrapped.post("/tool", content=f"req {i}")
        assert (a.status_code, a.content, a.headers["content-type"]) == (
            b.status_code,
            b.content,
            b.headers["content-type"],
        )
    assert not (tmp_path / "backend.jsonl").exists()


def test_control_request_never_reaches_the_app(tmp_path: Path) -> None:
    calls: list[str] = []
    resp = _client(tmp_path, calls).post(CONTROL_PATH, json={"block": 1, "count": 1})
    assert resp.status_code == 204
    assert calls == []


def test_armed_capture_records_exactly_count_requests(tmp_path: Path) -> None:
    client = _client(tmp_path, [])
    client.post(CONTROL_PATH, json={"block": 7, "count": 1})
    first = client.post("/tool?x=1", content="hello")
    client.post("/tool", content="second")
    client.post("/tool", content="third")
    rows = _records(tmp_path / "backend.jsonl", 1)
    assert len(rows) == 1
    row = rows[0]
    assert (row["block"], row["role"], row["method"], row["path"], row["query"]) == (
        7,
        "backend",
        "POST",
        "/tool",
        "x=1",
    )
    assert row["request"]["body"] == "hello"
    assert row["response"]["status"] == 200
    assert row["response"]["body"] == first.text
    assert row["response"]["bytes"] == len(first.content)
    assert row["server_ms"] >= 0


def test_large_streamed_response_reaches_the_client_whole(tmp_path: Path) -> None:
    client = _client(tmp_path, [])
    client.post(CONTROL_PATH, json={"block": 2, "count": 1})
    resp = client.post("/stream")
    assert len(resp.content) == 3 * len(SSE_FRAME)
    stored = _records(tmp_path / "backend.jsonl", 1)[0]["response"]
    assert stored["bytes"] == 3 * len(SSE_FRAME)
    assert stored["truncated"] is True
    assert len(stored["body"].encode()) <= BODY_LIMIT
    assert stored["body"].startswith("event: message")


def test_sensitive_headers_are_redacted(tmp_path: Path) -> None:
    client = _client(tmp_path, [])
    client.post(CONTROL_PATH, json={"block": 1, "count": 1})
    client.get("/tool", headers={"Authorization": "Bearer secret", "Cookie": "a=b"})
    headers = dict(_records(tmp_path / "backend.jsonl", 1)[0]["request"]["headers"])
    assert headers["authorization"] == "[redacted]"
    assert headers["cookie"] == "[redacted]"


def test_standalone_sse_get_and_delete_are_not_counted(tmp_path: Path) -> None:
    client = _client(tmp_path, [])
    client.post(CONTROL_PATH, json={"block": 4, "count": 1})
    client.get("/tool", headers={"accept": "text/event-stream"})
    client.delete("/tool")
    client.post("/tool", content="the one")
    rows = _records(tmp_path / "backend.jsonl", 1)
    assert [(r["method"], r["request"]["body"]) for r in rows] == [("POST", "the one")]


def test_new_connection_flag(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, capture=True) as lab:
        base = lab.server_urls["backend"]
        url = base + "/entitlements/licenses/LIC-9QX2-7KDM"
        out = tmp_path / "capture" / "backend.jsonl"
        httpx.post(base + CONTROL_PATH, json={"block": 1, "count": 2})
        with httpx.Client() as http:
            http.get(url)
            http.get(url)
        httpx.post(base + CONTROL_PATH, json={"block": 2, "count": 1})
        with httpx.Client() as fresh:
            fresh.get(url)
        rows = _records(out, 3)
        assert [r["new_connection"] for r in rows] == [True, False, True]


def test_lab_exposes_direct_server_urls(tmp_path: Path) -> None:
    netem = NetemConfig(one_way_ms=1.0, jitter_ms=0.0, at="client")
    with Lab(tmp_path, size=10, capture=True, netem=netem) as lab:
        assert set(lab.server_urls) >= {"backend", "mcp_http", "gateway", "sidecar"}
        mcp_port = lab.server_urls["mcp_http"].rsplit(":", 1)[1]
        assert not lab.endpoints.mcp_url.startswith(lab.server_urls["mcp_http"])  # clients go through the proxy
        assert httpx.post(lab.server_urls["mcp_http"] + CONTROL_PATH, json={"block": 0, "count": 0}).status_code == 204
        assert mcp_port.isdigit()
