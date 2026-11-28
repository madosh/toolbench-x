"""Arm name -> factory. The only place that knows which arms exist."""

from collections.abc import Callable

from arms.a0_direct import DirectArm
from arms.base import Arm, Endpoints
from arms.mcp_arms import a3, a4, a4h, a4j, a4l, a4n, a5
from arms.quiet import quiet_logging
from arms.utcp_http import a1, a1n, a1p, a6

quiet_logging()  # after the utcp import, which turns INFO logging on process-wide

ARMS: dict[str, Callable[[Endpoints], Arm]] = {
    "A0": DirectArm,
    "A1": a1,
    "A3": a3,
    "A4": a4,
    "A5": a5,
    "A6": a6,
}
# Not part of the default run; each answers one question about an arm. Select explicitly.
#   A1p: is A1's network cost the plugin's per-call session or the protocol?  (--arms A0,A1,A1p,A4)
#   A4j: what does SSE framing cost A4, compared with json_response=True?     (--arms A0,A4,A4j)
#   A4h: what does the high-level MCPServer cost over A4's low-level Server?   (--arms A0,A4,A4h)
#   A4l: what does the previous protocol era (2025-11-25, stateful) cost?     (--arms A0,A4,A4l)
#   A1n/A4n: what changes with an nginx gateway in front of the tools?         (--arms A0,A1,A1n,A4,A4n)
SENSITIVITY_ARMS: dict[str, Callable[[Endpoints], Arm]] = {
    "A1p": a1p,
    "A4j": a4j,
    "A4h": a4h,
    "A4l": a4l,
    "A1n": a1n,
    "A4n": a4n,
}
PLANNED_ARMS: dict[str, str] = {"A2": "UTCP over CLI call templates", "A7": "Code Mode"}
# The lab servers each arm's call passes through, outermost hop first (harness.lab role names).
# A3's stdio hop has no HTTP and is not captured; its backend hop is.
ARM_PATHS: dict[str, tuple[str, ...]] = {
    "A0": ("backend",),
    "A1": ("backend",),
    "A1p": ("backend",),
    "A3": ("backend",),
    "A4": ("mcp_http", "backend"),
    "A4j": ("mcp_http_json", "backend"),
    "A4h": ("mcp_http_hl", "backend"),
    "A4l": ("mcp_http_legacy", "backend"),
    "A5": ("gateway", "mcp_http", "backend"),
    # nginx is not a Python server, so its own hop is not captured; the hops behind it are.
    "A1n": ("backend",),
    "A4n": ("mcp_http", "backend"),
    "A6": ("sidecar", "backend"),
}
GOVERNANCE_PAIRS: tuple[tuple[str, str], ...] = (("A1", "A6"), ("A4", "A5"))


def make_arm(name: str, endpoints: Endpoints) -> Arm:
    if name in PLANNED_ARMS:
        raise ValueError(f"{name} ({PLANNED_ARMS[name]}) is planned for v0.2, not built in v0.1")
    return {**ARMS, **SENSITIVITY_ARMS}[name](endpoints)
