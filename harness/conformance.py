"""Conformance gate: every arm must return byte-identical results before anything is measured."""

from dataclasses import asdict, dataclass, field
from typing import Any

from arms.a0_direct import DirectArm
from arms.base import Arm
from backend.http_shape import canonical_bytes
from backend.payloads import PAYLOAD_TARGET_BYTES

# Every core tool once, with policy-allowed arguments (A5/A6 must let them through).
PROBES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("search_articles", {"query": "printer offline after update", "limit": 3}),
    ("get_ticket", {"ticket_id": "TCK-004211"}),
    ("create_ticket", {"customer_id": "CUS-10442", "subject": "Dock not charging", "priority": "high"}),
    ("get_device_status", {"device_id": "DEV-88213"}),
    ("list_devices", {"site_id": "SITE-031", "state": "online", "limit": 10}),
    ("send_command", {"device_id": "DEV-88213", "command": "reboot"}),
    ("get_license", {"license_key": "LIC-7F3A-22QK"}),
    ("check_warranty", {"serial_number": "SN-4410982"}),
    (
        "transfer_license",
        {"license_key": "LIC-7F3A-22QK", "target_account": "CUS-20931", "approval_id": "APR-118204"},
    ),
)


@dataclass(frozen=True)
class Mismatch:
    arm: str
    tool: str
    payload: str
    detail: str


@dataclass
class ConformanceReport:
    checks: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.checks > 0 and not self.mismatches

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": self.checks, "mismatches": [asdict(m) for m in self.mismatches]}


def _first_diff(a: bytes, b: bytes) -> str:
    i = next((k for k, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return f"differs at byte {i} (len {len(a)} vs reference {len(b)})"


async def check(
    arms: dict[str, Arm], set_payload: Any, payloads: tuple[str, ...] = tuple(PAYLOAD_TARGET_BYTES)
) -> ConformanceReport:
    """Probe every arm with every probe at every payload profile; compare to A0's raw body.

    `arms` must contain a set-up A0 (`DirectArm`); `set_payload(p)` switches the backend profile.
    """
    reference_arm = arms["A0"]
    assert isinstance(reference_arm, DirectArm)
    report = ConformanceReport()
    for payload in payloads:
        set_payload(payload)
        for tool, args in PROBES:
            reference = await reference_arm.raw(tool, args)
            for name, arm in arms.items():
                report.checks += 1
                try:
                    got = canonical_bytes(await arm.call(tool, args))
                except Exception as exc:  # noqa: BLE001 - every failure is a mismatch
                    report.mismatches.append(Mismatch(name, tool, payload, f"raised {exc!r}"))
                    continue
                if got != reference:
                    report.mismatches.append(Mismatch(name, tool, payload, _first_diff(got, reference)))
    return report
