"""A1p: same results as every other arm, one reused session, and no leak into A1."""

import aiohttp

from arms.base import Arm
from arms.utcp_pooled_protocol import PooledHttpCommunicationProtocol
from harness import conformance
from harness.bench import with_arms
from harness.lab import Lab


async def test_a1p_passes_conformance(lab: Lab) -> None:
    async def body(arms: dict[str, Arm]) -> conformance.ConformanceReport:
        return await conformance.check(arms, lambda p: lab.set_controls(payload=p))

    report = await with_arms(lab.endpoints, ("A0", "A1p"), body)
    lab.set_controls(payload="small")
    assert report.ok, report.mismatches


async def test_a1p_reuses_one_session_and_a1_does_not(lab: Lab) -> None:
    async def body(arms: dict[str, Arm]) -> tuple[object, object, object, object]:
        pooled = arms["A1p"]._client._protocol_for("http")  # type: ignore[attr-defined]
        stock = arms["A1"]._client._protocol_for("http")  # type: ignore[attr-defined]
        await arms["A1p"].call("get_license", {"license_key": "LIC-9QX2-7KDM"})
        first = pooled._pool
        await arms["A1p"].call("get_ticket", {"ticket_id": "TCK-004211"})
        await arms["A1"].call("get_ticket", {"ticket_id": "TCK-004211"})
        return pooled, stock, first, pooled._pool

    pooled, stock, first, second = await with_arms(lab.endpoints, ("A1", "A1p"), body)
    assert isinstance(pooled, PooledHttpCommunicationProtocol)
    assert not isinstance(stock, PooledHttpCommunicationProtocol)  # A1 keeps stock utcp-http
    assert first is second and first is not None  # one session across calls
    assert isinstance(first, aiohttp.ClientSession)
    assert isinstance(first.cookie_jar, aiohttp.DummyCookieJar)  # no state carried between calls
