"""An nginx reverse proxy in front of the tools, as most production APIs and MCP servers run.

Sensitivity arms A1n (stock UTCP through nginx) and A4n (MCP through nginx) use it. One nginx
process listens on one port: `/mcp` goes to A4's MCP server, everything else (the UTCP manual and
the tool routes) goes to the backend. It is configured the way a gateway in front of an API
usually is: HTTP/1.1 with keep-alive to its upstreams, so nginx reuses its own connections
whatever the client does, and the client's Host header passed through, so the backend writes
nginx's address into the UTCP manual and UTCP's calls come back through nginx.

nginx is not a Python dependency. The lab runs it from PATH (`apt install nginx`); tests that need
it are skipped when it is missing.
"""

import shutil
from pathlib import Path
from urllib.parse import urlsplit

from harness.tls import TlsFiles


def binary() -> str | None:
    return shutil.which("nginx")


def _host_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    if parts.hostname is None or parts.port is None:
        raise ValueError(f"need scheme://host:port, got {url!r}")
    return parts.hostname, parts.port


def _upstream_ssl(url: str, tls: TlsFiles | None) -> str:
    if tls is None:
        return ""
    host, _ = _host_port(url)
    # nginx checks the upstream certificate by name, not by IP address; the lab certificate
    # names loopback "localhost", so verify that name when the upstream is on loopback.
    name = "localhost" if host == "127.0.0.1" else host
    return (
        f"            proxy_ssl_trusted_certificate {tls.ca_cert.as_posix()};\n"
        "            proxy_ssl_verify on;\n"
        f"            proxy_ssl_name {name};\n"
        "            proxy_ssl_session_reuse on;\n"
    )


def render_config(
    *,
    listen_port: int,
    backend_url: str,
    mcp_url: str,
    prefix: Path,
    tls: TlsFiles | None,
    listen_host: str = "127.0.0.1",
) -> str:
    """nginx.conf for one lab instance. `backend_url` / `mcp_url` are scheme://host:port upstreams."""
    scheme = "https" if tls else "http"
    for url in (backend_url, mcp_url):
        if urlsplit(url).scheme != scheme:
            raise ValueError(f"upstream {url!r} does not match the lab's scheme {scheme!r}")
    bhost, bport = _host_port(backend_url)
    mhost, mport = _host_port(mcp_url)
    p = prefix.as_posix()
    listen = f"{listen_host}:{listen_port}" + (" ssl" if tls else "")
    server_tls = (
        f"        ssl_certificate {tls.server_cert.as_posix()};\n"
        f"        ssl_certificate_key {tls.server_key.as_posix()};\n"
        "        ssl_protocols TLSv1.3;\n"
        if tls
        else ""
    )
    return f"""worker_processes 1;
pid {p}/nginx.pid;
error_log {p}/error.log warn;
events {{ worker_connections 1024; }}
http {{
    access_log off;
    client_body_temp_path {p}/tmp/body;
    proxy_temp_path {p}/tmp/proxy;
    fastcgi_temp_path {p}/tmp/fastcgi;
    uwsgi_temp_path {p}/tmp/uwsgi;
    scgi_temp_path {p}/tmp/scgi;
    keepalive_timeout 75s;
    keepalive_requests 100000;

    upstream tbx_backend {{ server {bhost}:{bport}; keepalive 32; }}
    upstream tbx_mcp {{ server {mhost}:{mport}; keepalive 32; }}

    server {{
        listen {listen};
{server_tls}        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $http_host;

        location /mcp {{
            proxy_pass {scheme}://tbx_mcp;
            proxy_buffering off;
{_upstream_ssl(mcp_url, tls)}        }}
        location / {{
            proxy_pass {scheme}://tbx_backend;
{_upstream_ssl(backend_url, tls)}        }}
    }}
}}
"""


def command(conf: Path, prefix: Path) -> list[str]:
    exe = binary()
    if exe is None:
        raise RuntimeError("arms A1n/A4n need nginx on PATH (e.g. `sudo apt install nginx`)")
    if not (conf.is_absolute() and prefix.is_absolute()):
        raise ValueError("nginx resolves relative paths against its prefix; pass absolute paths")
    for sub in ("body", "proxy", "fastcgi", "uwsgi", "scgi"):
        (prefix / "tmp" / sub).mkdir(parents=True, exist_ok=True)
    return [
        exe,
        "-p",
        prefix.as_posix(),
        "-e",
        (prefix / "error.log").as_posix(),
        "-c",
        conf.as_posix(),
        "-g",
        "daemon off;",
    ]
