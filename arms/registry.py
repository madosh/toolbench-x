"""Arm name -> factory. The only place that knows which arms exist."""

from collections.abc import Callable

from arms.a0_direct import DirectArm
from arms.base import Arm, Endpoints
from arms.mcp_arms import a3, a4, a4h, a4j, a4l, a5
from arms.quiet import quiet_logging
from arms.utcp_http import a1, a1p, a6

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
SENSITIVITY_ARMS: dict[str, Callable[[Endpoints], Arm]] = {"A1p": a1p, "A4j": a4j, "A4h": a4h, "A4l": a4l}
PLANNED_ARMS: dict[str, str] = {"A2": "UTCP over CLI call templates", "A7": "Code Mode"}
GOVERNANCE_PAIRS: tuple[tuple[str, str], ...] = (("A1", "A6"), ("A4", "A5"))


def make_arm(name: str, endpoints: Endpoints) -> Arm:
    if name in PLANNED_ARMS:
        raise ValueError(f"{name} ({PLANNED_ARMS[name]}) is planned for v0.2, not built in v0.1")
    return {**ARMS, **SENSITIVITY_ARMS}[name](endpoints)
