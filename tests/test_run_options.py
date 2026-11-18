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


def test_capture_is_on_by_default() -> None:
    config = for_profile("local")
    assert config.capture is True
    assert config.label == "local"  # the default does not change run ids


def test_no_capture_flag_turns_it_off() -> None:
    from harness.bench import config_from_args

    assert config_from_args(["--profile", "local"]).capture is True
    assert config_from_args(["--profile", "local", "--no-capture"]).capture is False


def test_report_header_states_capture() -> None:
    import json

    from report.build import header

    meta = json.loads(Path("results/reference/20261110T190256Z-local-b56aa9/meta.json").read_text(encoding="utf-8"))
    conformance = {"ok": True, "checks": 1}
    meta["config"]["capture"] = True
    assert "capture: on (one probe call per block, untimed)" in header(meta, conformance)
    meta["config"]["capture"] = False
    assert "capture: off" in header(meta, conformance)
    del meta["config"]["capture"]  # runs from before the feature
    assert "capture: off" in header(meta, conformance)
