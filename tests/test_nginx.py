"""A1n/A4n: an nginx gateway in front of the tools, configured as production gateways usually are."""

from pathlib import Path

import httpx
import pytest

from arms.base import Arm, Endpoints
from arms.registry import make_arm
from harness import conformance
from harness import nginx as lab_nginx
from harness.bench import with_arms
from harness.lab import Lab
from harness.tls import TlsFiles

needs_nginx = pytest.mark.skipif(lab_nginx.binary() is None, reason="nginx is not on PATH")


def _conf(tls: TlsFiles | None = None, scheme: str = "http") -> str:
    return lab_nginx.render_config(
        listen_port=9000,
        backend_url=f"{scheme}://127.0.0.1:8100",
        mcp_url=f"{scheme}://127.0.0.1:8200",
        prefix=Path("/tmp/tbx-nginx"),
        tls=tls,
    )


def test_config_reuses_upstream_connections_and_keeps_the_client_host() -> None:
    conf = _conf()
    assert "upstream tbx_backend { server 127.0.0.1:8100; keepalive 32; }" in conf
    assert "upstream tbx_mcp { server 127.0.0.1:8200; keepalive 32; }" in conf
    assert "proxy_http_version 1.1;" in conf and 'proxy_set_header Connection "";' in conf
    assert "proxy_set_header Host $http_host;" in conf  # the UTCP manual must point back at nginx
    assert "location /mcp" in conf and "proxy_pass http://tbx_mcp;" in conf
    assert "proxy_pass http://tbx_backend;" in conf
    assert "ssl" not in conf


def test_config_with_tls_serves_tls13_and_verifies_its_upstreams() -> None:
    files = TlsFiles(Path("/t/ca.pem"), Path("/t/server.pem"), Path("/t/server.key"))
    conf = _conf(files, "https")
    assert "listen 127.0.0.1:9000 ssl;" in conf and "ssl_protocols TLSv1.3;" in conf
    assert "ssl_certificate /t/server.pem;" in conf
    assert conf.count("proxy_ssl_verify on;") == 2
    assert conf.count("proxy_ssl_trusted_certificate /t/ca.pem;") == 2
    assert conf.count("proxy_ssl_name localhost;") == 2  # nginx verifies names, not IP addresses
    assert "proxy_pass https://tbx_backend;" in conf


def test_config_refuses_an_upstream_on_the_wrong_scheme() -> None:
    with pytest.raises(ValueError, match="scheme"):
        _conf(None, "https")


@pytest.mark.parametrize("name", ["A1n", "A4n"])
def test_nginx_arms_need_an_nginx_lab(name: str) -> None:
    with pytest.raises(ValueError, match="nginx=True"):
        make_arm(name, Endpoints(backend_url="http://127.0.0.1:1"))


@needs_nginx
def test_nginx_starts_from_a_relative_work_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the bench's results path is usually relative
    with Lab(Path("results") / "run", nginx=True) as lab:
        assert httpx.get(lab.endpoints.nginx_url + "/utcp").status_code == 200


@needs_nginx
@pytest.mark.parametrize("tls", [False, True])
async def test_nginx_arms_pass_conformance_and_the_manual_points_at_nginx(tmp_path: Path, tls: bool) -> None:
    with Lab(tmp_path, size=10, nginx=True, tls=tls) as lab:

        async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
            return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small", "large"))

        report = await with_arms(lab.endpoints, ("A0", "A1", "A1n", "A4", "A4n"), body)
        assert report.ok, report.mismatches
        manual = httpx.get(lab.endpoints.nginx_url + "/utcp", verify=str(tmp_path / "tls" / "ca.pem") if tls else True)
        urls = [t["tool_call_template"]["url"] for t in manual.json()["tools"]]
        assert urls and all(u.startswith(lab.endpoints.nginx_url) for u in urls)
