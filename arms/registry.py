"""Arm name -> factory. The only place that knows which arms exist."""

from collections.abc import Callable

from arms.a0_direct import DirectArm
from arms.base import Arm, Endpoints
from arms.mcp_arms import a3, a4, a5
from arms.quiet import quiet_logging
from arms.utcp_http import a1, a6

quiet_logging()  # after the utcp import, which turns INFO logging on process-wide

ARMS: dict[str, Callable[[Endpoints], Arm]] = {
    "A0": DirectArm,
    "A1": a1,
    "A3": a3,
    "A4": a4,
    "A5": a5,
    "A6": a6,
}
PLANNED_ARMS: dict[str, str] = {"A2": "UTCP over CLI call templates", "A7": "Code Mode"}
GOVERNANCE_PAIRS: tuple[tuple[str, str], ...] = (("A1", "A6"), ("A4", "A5"))


def make_arm(name: str, endpoints: Endpoints) -> Arm:
    if name in PLANNED_ARMS:
        raise ValueError(f"{name} ({PLANNED_ARMS[name]}) is planned for v0.2, not built in v0.1")
    return ARMS[name](endpoints)
