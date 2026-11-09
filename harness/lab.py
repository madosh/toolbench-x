"""Start and stop every server process of one lab instance on free localhost ports.

backend ◀─(netem proxy, optional)─┬─ A0 / A1 clients
                                  ├─ MCP HTTP server ◀─ gateway (A5) ◀─ A4/A5 clients
                                  ├─ MCP stdio server (spawned by the A3 client)
                                  └─ sidecar (A6) ◀─ A6 client
"""

import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Literal

import httpx

from arms.base import Endpoints

REPO_ROOT = Path(__file__).resolve().parent.parent
NetemImpl = Literal["builtin", "toxiproxy"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_port(port: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(f"nothing listening on 127.0.0.1:{port} after {timeout}s")


@dataclass(frozen=True)
class NetemConfig:
    one_way_ms: float = 10.0
    jitter_ms: float = 2.5
    impl: NetemImpl = "builtin"


@dataclass
class Lab(AbstractContextManager["Lab"]):
    """`with Lab(work_dir, size=10, netem=None) as lab: lab.endpoints ...`"""

    work_dir: Path
    size: int = 10
    netem: NetemConfig | None = None
    json_mcp: bool = False  # also start an MCP HTTP server with json_response=True (sensitivity arm A4j)
    procs: dict[str, subprocess.Popen[bytes]] = field(default_factory=dict)
    endpoints: Endpoints = field(init=False)
    backend_direct_url: str = field(init=False)
    netem_impl: str = field(init=False, default="none")

    def _spawn(self, role: str, args: list[str], port: int) -> None:
        logs = self.work_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        out = (logs / f"{role}.log").open("ab")
        self.procs[role] = subprocess.Popen(
            [sys.executable, *args], cwd=REPO_ROOT, stdout=out, stderr=subprocess.STDOUT, env=os.environ.copy()
        )
        wait_for_port(port)

    def _start_netem(self, backend_port: int) -> str:
        assert self.netem is not None
        port = free_port()
        if self.netem.impl == "toxiproxy":
            self.netem_impl = _start_toxiproxy(self, backend_port, port)
        else:
            self._spawn(
                "netem",
                [
                    "-m",
                    "harness.netem_proxy",
                    "--listen",
                    str(port),
                    "--target",
                    str(backend_port),
                    "--one-way-ms",
                    str(self.netem.one_way_ms),
                    "--jitter-ms",
                    str(self.netem.jitter_ms),
                ],
                port,
            )
            self.netem_impl = "builtin"
        return f"http://127.0.0.1:{port}"

    def __enter__(self) -> "Lab":
        try:
            self._start_all()
        except BaseException:
            self.close()
            raise
        return self

    def _start_all(self) -> None:
        size = str(self.size)
        bport = free_port()
        self._spawn("backend", ["-m", "backend", "--port", str(bport), "--size", size], bport)
        self.backend_direct_url = f"http://127.0.0.1:{bport}"
        backend_url = self._start_netem(bport) if self.netem else self.backend_direct_url

        mport = free_port()
        mcp_args = ["--http", "--port", str(mport), "--backend", backend_url, "--size", size]
        self._spawn("mcp_http", ["-m", "arms.mcp_server", *mcp_args], mport)
        mcp_url = f"http://127.0.0.1:{mport}/mcp"

        gport = free_port()
        audit = self.work_dir / "audit"
        gw_args = ["--port", str(gport), "--upstream", mcp_url, "--audit", str(audit / "A5.jsonl")]
        self._spawn("gateway", ["-m", "policy.gateway", *gw_args, "--size", size], gport)

        sport = free_port()
        sc_args = ["--port", str(sport), "--upstream", backend_url, "--audit", str(audit / "A6.jsonl")]
        self._spawn("sidecar", ["-m", "policy.sidecar", *sc_args, "--size", size], sport)

        mcp_json_url = ""
        if self.json_mcp:
            jport = free_port()
            json_args = ["--http", "--json-response", "--port", str(jport), "--backend", backend_url, "--size", size]
            self._spawn("mcp_http_json", ["-m", "arms.mcp_server", *json_args], jport)
            mcp_json_url = f"http://127.0.0.1:{jport}/mcp"

        self.endpoints = Endpoints(
            backend_url=backend_url,
            mcp_url=mcp_url,
            gateway_url=f"http://127.0.0.1:{gport}/mcp",
            sidecar_url=f"http://127.0.0.1:{sport}",
            mcp_json_url=mcp_json_url,
            catalogue_size=self.size,
        )

    def set_controls(self, **controls: Any) -> dict[str, Any]:
        """Change backend run controls (payload, latency, fault) between blocks."""
        resp = httpx.post(self.backend_direct_url + "/_control", json=controls, timeout=10)
        resp.raise_for_status()
        return dict(resp.json())

    def server_pids(self) -> dict[str, int]:
        return {role: p.pid for role, p in self.procs.items() if p.poll() is None}

    def close(self) -> None:
        for proc in self.procs.values():
            if proc.poll() is None:
                proc.terminate()
        for proc in self.procs.values():
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.procs.clear()

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()


def _start_toxiproxy(lab: Lab, backend_port: int, listen_port: int) -> str:
    """Toxiproxy: `TOXIPROXY_URL` if set, else spawn `toxiproxy-server`. Returns the impl label."""
    assert lab.netem is not None
    api = os.environ.get("TOXIPROXY_URL")
    if not api:
        binary = shutil.which("toxiproxy-server")
        if binary is None:
            raise RuntimeError("netem impl 'toxiproxy' needs toxiproxy-server on PATH or TOXIPROXY_URL")
        api_port = free_port()
        out = (lab.work_dir / "logs" / "toxiproxy.log").open("ab")
        lab.procs["netem"] = subprocess.Popen(
            [binary, "-host", "127.0.0.1", "-port", str(api_port)], stdout=out, stderr=subprocess.STDOUT
        )
        wait_for_port(api_port)
        api = f"http://127.0.0.1:{api_port}"
    proxy = {"name": "tbx_backend", "listen": f"127.0.0.1:{listen_port}", "upstream": f"127.0.0.1:{backend_port}"}
    httpx.post(f"{api}/proxies", json=proxy, timeout=10).raise_for_status()
    for stream in ("upstream", "downstream"):
        toxic = {
            "type": "latency",
            "stream": stream,
            "attributes": {"latency": round(lab.netem.one_way_ms), "jitter": round(lab.netem.jitter_ms)},
        }
        httpx.post(f"{api}/proxies/tbx_backend/toxics", json=toxic, timeout=10).raise_for_status()
    wait_for_port(listen_port)
    return "toxiproxy"
