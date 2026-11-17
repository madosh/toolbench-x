"""Run options that move the lab toward production: HTTPS and a slow tool behind the API."""

import time
from dataclasses import replace
from pathlib import Path

import httpx

from harness.config import for_profile
from harness.lab import Lab


def test_run_label_names_every_option_that_changes_the_measurement() -> None:
    base = for_profile("netem-remote")
    assert base.label == "netem-remote"
    assert replace(base, tls=True).label == "netem-remote-tls"
    assert replace(base, tls=True, tool_latency_ms=20.0).label == "netem-remote-tls-tool20ms"
    assert replace(for_profile("local"), tool_latency_ms=200.0).label == "local-tool200ms"


def test_tool_latency_is_spent_inside_the_backend(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10) as lab:
        url = lab.backend_direct_url + "/entitlements/licenses/LIC-9QX2-7KDM"
        with httpx.Client() as http:
            http.get(url)
            t0 = time.perf_counter()
            http.get(url)
            fast = time.perf_counter() - t0
            lab.set_controls(latency_ms=50.0, jitter_ms=0.0)
            lab.set_controls(payload="medium")  # a later payload switch keeps the latency
            t0 = time.perf_counter()
            http.get(url)
            slow = time.perf_counter() - t0
    assert slow >= 0.050
    assert slow - fast >= 0.045
