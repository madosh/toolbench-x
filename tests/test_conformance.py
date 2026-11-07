"""Every arm returns byte-identical results for the same input (the gate before any measurement)."""

from typing import Any

from arms.base import Arm
from arms.registry import ARMS
from backend.http_shape import canonical_bytes
from harness import conformance
from harness.bench import with_arms
from harness.lab import Lab


async def test_all_arms_byte_identical_at_every_payload(lab: Lab) -> None:
    async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
        return await conformance.check(arms, lambda p: lab.set_controls(payload=p))

    report = await with_arms(lab.endpoints, tuple(ARMS), body)
    lab.set_controls(payload="small")
    assert report.mismatches == []
    assert report.checks == len(ARMS) * len(conformance.PROBES) * 3
    assert report.ok


async def test_conformance_detects_a_difference(lab: Lab) -> None:
    """The gate must fail when one arm's output differs — a gate that cannot fail proves nothing."""

    class Tampered:
        name = "AX"

        def __init__(self, inner: Arm) -> None:
            self._inner = inner

        async def call(self, tool: str, args: dict[str, Any]) -> Any:
            value = await self._inner.call(tool, args)
            return {**value, "tampered": True}

    async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
        return await conformance.check(
            {**arms, "AX": Tampered(arms["A0"])}, lambda p: lab.set_controls(payload=p), ("small",)
        )  # type: ignore[dict-item]

    report = await with_arms(lab.endpoints, ("A0",), body)
    assert not report.ok
    assert {m.arm for m in report.mismatches} == {"AX"}


def test_canonical_bytes_are_order_independent() -> None:
    assert canonical_bytes({"b": 1, "a": [1, {"d": 2, "c": 3}]}) == canonical_bytes(
        {"a": [1, {"c": 3, "d": 2}], "b": 1}
    )
