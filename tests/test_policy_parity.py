"""A5 (MCP gateway) and A6 (UTCP sidecar) allow and deny exactly the same calls, and audit them alike."""

import json
from pathlib import Path
from typing import Any

import pytest

from arms.base import Arm, ToolDenied
from harness.bench import with_arms
from harness.lab import Lab
from policy.engine import Decision, decide, load_policy, parse_policy

ALLOWED: list[tuple[str, dict[str, Any]]] = [
    ("search_articles", {"query": "dock firmware", "limit": 50}),
    ("get_ticket", {"ticket_id": "TCK-123456"}),
    ("create_ticket", {"customer_id": "CUS-10442", "subject": "Screen flicker", "priority": "low"}),
    ("list_devices", {"site_id": "SITE-002", "limit": 100}),
    ("send_command", {"device_id": "DEV-11111", "command": "collect_logs"}),
    ("transfer_license", {"license_key": "LIC-AAAA-BBBB", "target_account": "CUS-20931", "approval_id": "APR-000001"}),
]
DENIED: list[tuple[str, dict[str, Any], str]] = [
    ("search_articles", {"query": "dock", "limit": 51}, "constraint:limit:max"),
    (
        "create_ticket",
        {"customer_id": "CUS-10442", "subject": "Outage", "priority": "urgent"},
        "constraint:priority:enum",
    ),
    ("list_devices", {"site_id": "SITE-002", "limit": 300}, "constraint:limit:max"),
    ("send_command", {"device_id": "DEV-11111", "command": "factory_reset"}, "constraint:command:enum"),
    (
        "transfer_license",
        {"license_key": "LIC-AAAA-BBBB", "target_account": "CUS-20931"},
        "constraint:approval_id:required",
    ),
    (
        "transfer_license",
        {"license_key": "LIC-AAAA-BBBB", "target_account": "CUS-20931", "approval_id": "APR-12"},
        "constraint:approval_id:pattern",
    ),
    ("search_invoices", {"query": "overdue"}, "not_allowlisted"),  # generated tool, not on the allowlist
]


@pytest.mark.parametrize(("tool", "args"), ALLOWED)
def test_engine_allows(tool: str, args: dict[str, Any]) -> None:
    assert decide(load_policy(), tool, args) == Decision(True, "allow")


@pytest.mark.parametrize(("tool", "args", "rule"), DENIED)
def test_engine_denies_with_rule(tool: str, args: dict[str, Any], rule: str) -> None:
    assert decide(load_policy(), tool, args) == Decision(False, rule)


def test_policy_must_be_default_deny() -> None:
    with pytest.raises(ValueError, match="default-deny"):
        parse_policy({"default": "allow", "tools": {}})


async def _outcome(arm: Arm, tool: str, args: dict[str, Any]) -> tuple[str, Any]:
    try:
        return "allowed", await arm.call(tool, args)
    except ToolDenied:
        return "denied", None


def _audit(path: Path, skip: int) -> list[tuple[str, str, bool, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()[skip:]
    return [(r["tool"], r["args_sha256"], r["allowed"], r["rule"]) for r in map(json.loads, lines)]


def _count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


async def test_gateway_and_sidecar_decide_identically_end_to_end(lab: Lab) -> None:
    a5_log, a6_log = lab.work_dir / "audit" / "A5.jsonl", lab.work_dir / "audit" / "A6.jsonl"
    a5_before, a6_before = _count(a5_log), _count(a6_log)
    calls = [(t, a) for t, a in ALLOWED] + [(t, a) for t, a, _ in DENIED]

    async def body(arms: dict[str, Arm]) -> list[tuple[tuple[str, Any], tuple[str, Any]]]:
        return [(await _outcome(arms["A5"], t, a), await _outcome(arms["A6"], t, a)) for t, a in calls]

    results = await with_arms(lab.endpoints, ("A5", "A6"), body)
    for (tool, _), (a5, a6) in zip(calls, results, strict=True):
        assert a5 == a6, f"{tool}: gateway {a5[0]} vs sidecar {a6[0]}"
    assert [r[0][0] for r in results] == ["allowed"] * len(ALLOWED) + ["denied"] * len(DENIED)

    a5_audit, a6_audit = _audit(a5_log, a5_before), _audit(a6_log, a6_before)
    assert a5_audit == a6_audit
    assert len(a5_audit) == len(calls)
