"""Start and stop every server process of one lab instance on free localhost ports.

backend ◀─(netem proxy, optional)─┬─ A0 / A1 clients
                                  ├─ MCP HTTP server ◀─ gateway (A5) ◀─ A4/A5 clients
                                  ├─ MCP stdio server (spawned by the A3 client)
                                  └─ sidecar (A6) ◀─ A6 client

That is `netem_at="backend"`: the tools are remote, protocol servers run next to the agent.
With `netem_at="client"` the proxy sits in front of whatever each client talks to first
(backend, MCP HTTP server, gateway, sidecar) and those servers reach the backend directly:
the protocol servers are remote, next to the tools. The stdio server (A3) is local by
definition, so it reaches the backend through the proxy in both placements.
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
from harness import nginx as lab_nginx
from harness import tls as lab_tls
from harness.serving import BIND_HOST_ENV, CAPTURE_DIR_ENV, CAPTURE_ROLE_ENV, PUBLIC_HOST_ENV

# Lab servers that run through harness.serving.serve (latency proxies are not among them).
SERVER_ROLES = frozenset(
    {"backend", "mcp_http", "gateway", "sidecar", "mcp_http_json", "mcp_http_hl", "mcp_http_legacy"}
)

REPO_ROOT = Path(__file__).resolve().parent.parent
NetemImpl = Literal["builtin", "toxiproxy"]
NetemAt = Literal["backend", "client"]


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
    at: NetemAt = "backend"


@dataclass
class Lab(AbstractContextManager["Lab"]):
    """`with Lab(work_dir, size=10, netem=None) as lab: lab.endpoints ...`"""

    work_dir: Path
    size: int = 10
    netem: NetemConfig | None = None
    json_mcp: bool = False  # also start an MCP HTTP server with json_response=True (sensitivity arm A4j)
    hl_mcp: bool = False  # also start an MCP HTTP server built on MCPServer (sensitivity arm A4h)
    tls: bool = False  # every lab server serves HTTPS with a per-run test CA (harness/tls.py)
    capture: bool = False  # lab servers record armed probe calls into <work_dir>/capture/ (harness/capture.py)
    legacy_mcp: bool = False  # also start a stateful MCP HTTP server for handshake-era clients (sensitivity arm A4l)
    nginx: bool = False  # also start an nginx reverse proxy in front of the backend and A4's server (A1n, A4n)
    # The tool side on its own machine (harness/toolside.py). On that machine `public_host` makes every
    # server listen on all interfaces and accept that address; on the agent's machine `remote` is the
    # tool side's manifest, and the lab starts no servers of its own.
    public_host: str | None = None
    remote: dict[str, Any] | None = None
    procs: dict[str, subprocess.Popen[bytes]] = field(default_factory=dict)
    server_urls: dict[str, str] = field(default_factory=dict)  # role -> direct URL, never through a proxy
    endpoints: Endpoints = field(init=False)
    backend_direct_url: str = field(init=False)
    netem_impl: str = field(init=False, default="none")
    _undo_tls: Any = field(init=False, default=None)
    _tls_files: lab_tls.TlsFiles | None = field(init=False, default=None)
    _nginx_direct_url: str = field(init=False, default="")

    @property
    def scheme(self) -> str:
        return "https" if self.tls else "http"

    def manifest(self) -> dict[str, Any]:
        """What a lab on the agent's machine needs: each server's address as seen from there."""
        if not self.public_host:
            raise ValueError("a manifest needs a lab started with public_host")
        public = f"://{self.public_host}:"
        servers = dict(self.server_urls)
        if self._nginx_direct_url:
            servers["nginx"] = self._nginx_direct_url
        return {
            "version": 1,
            "public_host": self.public_host,
            "scheme": self.scheme,
            "size": self.size,
            "servers": {role: url.replace("://127.0.0.1:", public) for role, url in servers.items()},
            "ca_pem": self._tls_files.ca_cert.read_text() if self._tls_files else None,
        }

    def _spawn(self, role: str, args: list[str], port: int, cmd: list[str] | None = None) -> None:
        """Start `python <args>` (or `cmd` as given) and wait until it listens on `port`."""
        logs = self.work_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        out = (logs / f"{role}.log").open("ab")
        env = os.environ.copy()
        if self.public_host:
            env.update({BIND_HOST_ENV: "0.0.0.0", PUBLIC_HOST_ENV: self.public_host})  # noqa: S104 - the tool side's VM
        if role in SERVER_ROLES:
            self.server_urls[role] = f"{self.scheme}://127.0.0.1:{port}"
            if self.capture:
                env.update({CAPTURE_DIR_ENV: str(self.work_dir / "capture"), CAPTURE_ROLE_ENV: role})
        self.procs[role] = subprocess.Popen(
            cmd or [sys.executable, *args], cwd=REPO_ROOT, stdout=out, stderr=subprocess.STDOUT, env=env
        )
        wait_for_port(port)

    def _start_netem(self, target_port: int, role: str = "netem") -> str:
        """Put a latency proxy in front of `target_port`; returns the proxy's base URL."""
        assert self.netem is not None
        port = free_port()
        if self.netem.impl == "toxiproxy":
            self.netem_impl = _start_toxiproxy(self, target_port, port)
        else:
            self._spawn(
                role,
                [
                    "-m",
                    "harness.netem_proxy",
                    "--listen",
                    str(port),
                    "--target",
                    str(target_port),
                    "--one-way-ms",
                    str(self.netem.one_way_ms),
                    "--jitter-ms",
                    str(self.netem.jitter_ms),
                ],
                port,
            )
            self.netem_impl = "builtin"
        return f"{self.scheme}://127.0.0.1:{port}"

    def _client_url(self, role: str, port: int) -> str:
        """Base URL a client uses for the server on `port`: through its own proxy when the
        network sits on the client side, direct otherwise."""
        if self.netem and self.netem.at == "client":
            return self._start_netem(port, f"netem_{role}")
        return f"{self.scheme}://127.0.0.1:{port}"

    def __enter__(self) -> "Lab":
        try:
            self._start_all()
        except BaseException:
            self.close()
            raise
        return self

    def _start_remote(self, m: dict[str, Any]) -> None:
        """Use servers another machine runs (harness/toolside.py); start none here."""
        if self.netem is not None:
            raise ValueError("a remote tool side is reached across a real network; do not add a simulated one")
        if (m["scheme"], m["size"]) != (self.scheme, self.size):
            raise ValueError(
                f"tool side serves {m['scheme']} with size {m['size']}; this lab wants {self.scheme}, {self.size}"
            )
        if self.tls:
            ca = self.work_dir / "tls" / "ca.pem"
            ca.parent.mkdir(parents=True, exist_ok=True)
            ca.write_text(m["ca_pem"])
            self._undo_tls = lab_tls.trust(ca)
        s: dict[str, str] = m["servers"]
        self.server_urls = {role: url for role, url in s.items() if role in SERVER_ROLES}
        self.backend_direct_url = s["backend"]
        self.netem_impl = "remote"

        def mcp(role: str) -> str:
            return s[role] + "/mcp" if role in s else ""

        self.endpoints = Endpoints(
            backend_url=s["backend"],
            mcp_url=mcp("mcp_http"),
            gateway_url=mcp("gateway"),
            sidecar_url=s["sidecar"],
            mcp_json_url=mcp("mcp_http_json"),
            mcp_hl_url=mcp("mcp_http_hl"),
            mcp_legacy_url=mcp("mcp_http_legacy"),
            nginx_url=s.get("nginx", ""),
            catalogue_size=self.size,
        )

    def _start_all(self) -> None:
        if self.remote is not None:
            self._start_remote(self.remote)
            return
        if self.tls:
            extra = (self.public_host,) if self.public_host else ()
            self._tls_files = lab_tls.make_test_ca(self.work_dir / "tls", extra_ips=extra)
            self._undo_tls = lab_tls.enable(self._tls_files)
        size = str(self.size)
        remote_servers = self.netem is not None and self.netem.at == "client"
        if remote_servers and self.netem is not None and self.netem.impl != "builtin":
            raise ValueError("the client-side network placement needs the built-in proxy (one proxy per server)")
        bport = free_port()
        self._spawn("backend", ["-m", "backend", "--port", str(bport), "--size", size], bport)
        self.backend_direct_url = f"{self.scheme}://127.0.0.1:{bport}"
        # What clients (and the always-local stdio server) use to reach the backend.
        backend_url = self._start_netem(bport) if self.netem else self.backend_direct_url
        # What the lab's own servers use: across the network when it sits in front of the
        # backend, the direct address when they are deployed next to it.
        upstream = self.backend_direct_url if remote_servers else backend_url

        mport = free_port()
        mcp_args = ["--http", "--port", str(mport), "--backend", upstream, "--size", size]
        self._spawn("mcp_http", ["-m", "arms.mcp_server", *mcp_args], mport)

        gport = free_port()
        audit = self.work_dir / "audit"
        gw_upstream = f"{self.scheme}://127.0.0.1:{mport}/mcp"  # the gateway always sits next to the MCP server
        gw_args = ["--port", str(gport), "--upstream", gw_upstream, "--audit", str(audit / "A5.jsonl")]
        self._spawn("gateway", ["-m", "policy.gateway", *gw_args, "--size", size], gport)

        sport = free_port()
        sc_args = ["--port", str(sport), "--upstream", upstream, "--audit", str(audit / "A6.jsonl")]
        self._spawn("sidecar", ["-m", "policy.sidecar", *sc_args, "--size", size], sport)

        mcp_json_url = ""
        if self.json_mcp:
            jport = free_port()
            json_args = ["--http", "--json-response", "--port", str(jport), "--backend", upstream, "--size", size]
            self._spawn("mcp_http_json", ["-m", "arms.mcp_server", *json_args], jport)
            mcp_json_url = self._client_url("mcp_http_json", jport) + "/mcp"

        mcp_hl_url = ""
        if self.hl_mcp:
            hport = free_port()
            hl_args = ["--port", str(hport), "--backend", upstream, "--size", size]
            self._spawn("mcp_http_hl", ["-m", "arms.mcp_server_hl", *hl_args], hport)
            mcp_hl_url = self._client_url("mcp_http_hl", hport) + "/mcp"

        mcp_legacy_url = ""
        if self.legacy_mcp:
            lport = free_port()
            legacy_args = ["--http", "--stateful", "--port", str(lport), "--backend", upstream, "--size", size]
            self._spawn("mcp_http_legacy", ["-m", "arms.mcp_server", *legacy_args], lport)
            mcp_legacy_url = self._client_url("mcp_http_legacy", lport) + "/mcp"

        nginx_url = ""
        if self.nginx:
            nport = free_port()
            prefix = (self.work_dir / "nginx").resolve()  # nginx resolves relative paths against its prefix
            prefix.mkdir(parents=True, exist_ok=True)
            conf = prefix / "nginx.conf"
            # nginx sits next to the tools, like the gateway: it reaches A4's MCP server directly
            # and the backend the same way the lab's other servers do.
            conf.write_text(
                lab_nginx.render_config(
                    listen_port=nport,
                    listen_host="0.0.0.0" if self.public_host else "127.0.0.1",  # noqa: S104
                    backend_url=upstream,
                    mcp_url=f"{self.scheme}://127.0.0.1:{mport}",
                    prefix=prefix,
                    tls=self._tls_files,
                )
            )
            self._spawn("nginx", [], nport, cmd=lab_nginx.command(conf, prefix))
            self._nginx_direct_url = f"{self.scheme}://127.0.0.1:{nport}"
            nginx_url = self._client_url("nginx", nport)

        self.endpoints = Endpoints(
            backend_url=backend_url,
            mcp_url=self._client_url("mcp_http", mport) + "/mcp",
            gateway_url=self._client_url("gateway", gport) + "/mcp",
            sidecar_url=self._client_url("sidecar", sport),
            mcp_json_url=mcp_json_url,
            mcp_hl_url=mcp_hl_url,
            mcp_legacy_url=mcp_legacy_url,
            nginx_url=nginx_url,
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
        if self._undo_tls is not None:
            self._undo_tls()
            self._undo_tls = None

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
