"""The tool side on its own machine: a lab that starts no servers uses another lab's, by manifest.

Both labs run in this process here. The tool side listens on all interfaces and is reached at
127.0.0.2, an address the MCP SDK's loopback default would refuse, so the test also proves the
servers accept the public address they are given. Skipped on Windows, where listening on all
interfaces asks the user to allow it through the firewall.
"""

import sys
from pathlib import Path

import pytest

from arms.base import Arm
from arms.registry import ARMS, SENSITIVITY_ARMS
from harness import conformance
from harness import nginx as lab_nginx
from harness.bench import with_arms
from harness.config import BenchConfig
from harness.lab import Lab, NetemConfig

PUBLIC = "127.0.0.2"
HAVE_NGINX = lab_nginx.binary() is not None
ARM_NAMES = tuple(
    sorted(
        {a for a in {*ARMS, *SENSITIVITY_ARMS} if HAVE_NGINX or a not in ("A1n", "A4n")}, key=lambda a: (a != "A0", a)
    )
)
not_windows = pytest.mark.skipif(sys.platform == "win32", reason="listening on all interfaces prompts the firewall")


def _tool_lab(path: Path, tls: bool) -> Lab:
    return Lab(path, tls=tls, json_mcp=True, hl_mcp=True, legacy_mcp=True, nginx=HAVE_NGINX, public_host=PUBLIC)


@not_windows
@pytest.mark.parametrize("tls", [False, True])
async def test_every_arm_passes_conformance_against_a_remote_tool_side(tmp_path: Path, tls: bool) -> None:
    with _tool_lab(tmp_path / "tools", tls) as tools:
        manifest = tools.manifest()
        assert all(f"://{PUBLIC}:" in url for url in manifest["servers"].values())
        assert (manifest["ca_pem"] is not None) == tls
        with Lab(tmp_path / "agent", tls=tls, remote=manifest) as lab:
            assert not lab.procs, "the agent's lab must not start servers of its own"
            assert lab.endpoints.backend_url == manifest["servers"]["backend"]

            async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
                return await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small",))

            report = await with_arms(lab.endpoints, ARM_NAMES, body)
            assert report.ok, report.mismatches


def test_a_manifest_needs_a_public_host(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="public_host"):
        Lab(tmp_path).manifest()


@pytest.mark.parametrize(
    ("lab_kwargs", "match"),
    [
        ({"netem": NetemConfig()}, "real network"),
        ({"tls": True}, "https"),
        ({"size": 40}, "size"),
    ],
)
def test_the_agent_lab_refuses_a_mismatched_setup(tmp_path: Path, lab_kwargs: dict, match: str) -> None:
    manifest = {"scheme": "http", "size": 10, "servers": {}, "ca_pem": None}
    with pytest.raises(ValueError, match=match), Lab(tmp_path, remote=manifest, **lab_kwargs):
        pass


def test_remote_runs_are_labelled() -> None:
    assert BenchConfig(remote_tools="m.json", tls=True).label == "local-remote-tools-tls"
