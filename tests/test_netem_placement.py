"""Where the simulated network sits (SPEC §9): in front of the backend, or in front of each
client's first hop. Either way every arm must cross it exactly once and stay conformant."""

import time
from pathlib import Path

import httpx
import pytest

from arms.base import Arm
from arms.registry import ARMS
from harness import conformance
from harness.bench import with_arms
from harness.config import BenchConfig
from harness.lab import Lab, NetemConfig

FAST = {"one_way_ms": 20.0, "jitter_ms": 0.0}  # 40 ms RTT: well above loopback noise and timer ticks
PROXIED_SERVERS = ("netem_mcp_http", "netem_gateway", "netem_sidecar")


def test_profiles_map_to_a_placement() -> None:
    assert BenchConfig(profile="netem").netem_at == "backend"
    assert BenchConfig(profile="netem-remote").netem_at == "client"
    assert BenchConfig(profile="netem-remote").netem and not BenchConfig(profile="local").netem


def _one_call_seconds(url: str) -> float:
    """One GET on a connection that is already open, so only the per-request delay is timed."""
    with httpx.Client(timeout=10) as client:
        client.get(url).raise_for_status()
        t0 = time.perf_counter()
        client.get(url).raise_for_status()
        return time.perf_counter() - t0


async def test_client_side_placement_proxies_every_first_hop(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, netem=NetemConfig(at="client", **FAST)) as lab:
        assert set(PROXIED_SERVERS) <= set(lab.procs)
        direct = lab.backend_direct_url
        assert direct not in (lab.endpoints.backend_url, lab.endpoints.sidecar_url)

        # The sidecar's manual must send calls back through the proxy, not around it.
        manual = httpx.get(lab.endpoints.sidecar_url + "/utcp", timeout=10).json()
        urls = [t["tool_call_template"]["url"] for t in manual["tools"]]
        assert urls and all(u.startswith(lab.endpoints.sidecar_url + "/") for u in urls)

        # Sidecar -> backend is direct here: a call through the sidecar crosses the network once.
        one_hop = _one_call_seconds(lab.endpoints.backend_url + "/entitlements/licenses/LIC-7F3A-22QK")
        via_sidecar = _one_call_seconds(lab.endpoints.sidecar_url + "/entitlements/licenses/LIC-7F3A-22QK")
        assert one_hop > 0.035
        assert via_sidecar < 1.6 * one_hop

        async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
            return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small",))

        report = await with_arms(lab.endpoints, tuple(ARMS), body)
        assert report.ok, report.mismatches


def test_backend_side_placement_keeps_protocol_servers_local(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, netem=NetemConfig(at="backend", **FAST)) as lab:
        assert "netem" in lab.procs and not set(PROXIED_SERVERS) & set(lab.procs)
        assert lab.endpoints.backend_url != lab.backend_direct_url
        # The sidecar is local and its upstream is across the network: still exactly one crossing.
        one_hop = _one_call_seconds(lab.endpoints.backend_url + "/entitlements/licenses/LIC-7F3A-22QK")
        via_sidecar = _one_call_seconds(lab.endpoints.sidecar_url + "/entitlements/licenses/LIC-7F3A-22QK")
        assert one_hop > 0.035
        assert 0.035 < via_sidecar < 1.6 * one_hop


def test_client_side_placement_refuses_toxiproxy(tmp_path: Path) -> None:
    with (
        pytest.raises(ValueError, match="built-in proxy"),
        Lab(tmp_path, size=10, netem=NetemConfig(impl="toxiproxy", at="client")),
    ):
        pass
