"""`--tls`: every arm passes conformance over verified HTTPS, on TLS 1.3, and the lab cleans up."""

import os
import socket
import ssl
from pathlib import Path

import httpx
import pytest

from arms.base import Arm
from arms.registry import ARMS, SENSITIVITY_ARMS
from harness import conformance
from harness import nginx as lab_nginx
from harness.bench import with_arms
from harness.lab import Lab, NetemConfig

HAVE_NGINX = lab_nginx.binary() is not None  # A1n/A4n run where nginx is installed (CI, the VM)
ALL_ARMS = tuple(
    sorted(
        {a for a in {*ARMS, *SENSITIVITY_ARMS} if HAVE_NGINX or a not in ("A1n", "A4n")},
        key=lambda a: (a != "A0", a),
    )
)


async def test_every_arm_passes_conformance_over_https(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, tls=True, json_mcp=True, hl_mcp=True, legacy_mcp=True, nginx=HAVE_NGINX) as lab:
        assert lab.endpoints.backend_url.startswith("https://")
        assert lab.endpoints.mcp_url.startswith("https://")

        async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
            return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small",))

        report = await with_arms(lab.endpoints, ALL_ARMS, body)
        assert report.ok, report.mismatches


@pytest.mark.parametrize("at", ["backend", "client"])
async def test_https_passes_through_the_latency_proxy(tmp_path: Path, at: str) -> None:
    netem = NetemConfig(one_way_ms=1.0, jitter_ms=0.0, at=at)  # type: ignore[arg-type]
    with Lab(tmp_path, size=10, tls=True, netem=netem) as lab:

        async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
            return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small",))

        report = await with_arms(lab.endpoints, ("A0", "A1", "A4", "A5", "A6"), body)
        assert report.ok, report.mismatches


def test_servers_speak_tls13_and_the_lab_restores_the_environment(tmp_path: Path) -> None:
    before = os.environ.get("SSL_CERT_FILE")
    with Lab(tmp_path, size=10, tls=True) as lab:
        host, port = lab.backend_direct_url.removeprefix("https://").split(":")
        ctx = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
        with socket.create_connection((host, int(port))) as raw, ctx.wrap_socket(raw, server_hostname=host) as tls:
            assert tls.version() == "TLSv1.3"
        with pytest.raises(httpx.HTTPError):  # plain HTTP is not served
            httpx.get(lab.backend_direct_url.replace("https://", "http://") + "/utcp", timeout=5)
    assert os.environ.get("SSL_CERT_FILE") == before
