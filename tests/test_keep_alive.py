"""Lab servers keep idle connections longer than any client does, so reuse never races a close."""

import socket
import time
from pathlib import Path

import aiohttp
import httpx
import httpx2

from harness.lab import Lab
from harness.serving import SERVER_KEEP_ALIVE_S

REPO_ROOT = Path(__file__).resolve().parent.parent


async def test_server_keep_alive_outlasts_every_client_library_default() -> None:
    connector = aiohttp.TCPConnector()
    try:
        client_expiries = {
            "httpx": httpx.Limits().keepalive_expiry,
            "httpx2": httpx2.Limits().keepalive_expiry,
            "aiohttp": connector._keepalive_timeout,  # noqa: SLF001 - its default has no public accessor
        }
    finally:
        await connector.close()
    for library, expiry in client_expiries.items():
        assert expiry is not None and expiry < SERVER_KEEP_ALIVE_S, library


def test_every_lab_server_starts_through_serve() -> None:
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for folder in ("arms", "backend", "harness", "policy")
        for path in (REPO_ROOT / folder).rglob("*.py")
        if "uvicorn.run(" in path.read_text(encoding="utf-8") and path.name != "serving.py"
    ]
    assert offenders == []


def _get(sock: socket.socket, host: str) -> bytes:
    sock.sendall(f"GET /utcp HTTP/1.1\r\nHost: {host}\r\nConnection: keep-alive\r\n\r\n".encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(65536)
        assert chunk, "server closed the connection"
        head += chunk
    headers, _, body = head.partition(b"\r\n\r\n")
    length = next(int(h.split(b":")[1]) for h in headers.split(b"\r\n") if h.lower().startswith(b"content-length"))
    while len(body) < length:
        body += sock.recv(65536)
    return headers.split(b"\r\n")[0]


def test_an_idle_connection_survives_past_the_old_five_second_timeout(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10) as lab:
        host_port = lab.backend_direct_url.removeprefix("http://")
        host, port = host_port.split(":")
        with socket.create_connection((host, int(port)), timeout=10) as sock:
            assert b"200" in _get(sock, host_port)
            time.sleep(6.5)  # longer than uvicorn's default 5 s and the HTTP clients' 5 s expiry
            assert b"200" in _get(sock, host_port)  # same socket: the server kept it open
