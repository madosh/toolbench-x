"""Deterministic generator that pads the catalogue with plausible enterprise tools.

Names and descriptions read like real operations (`list_open_incidents`,
`get_firmware_version`), never `tool_37`. Same input -> same output, always.
"""

import random
from dataclasses import dataclass

from backend.catalogue import ToolSpec

SEED = 20261107


@dataclass(frozen=True)
class _Noun:
    name: str  # snake_case singular
    human: str  # human-readable singular
    id_prefix: str
    detail: str  # what a "get" returns


# Domain -> nouns. Invented, generic enterprise shapes; no real company vocabulary.
_DOMAINS: dict[str, tuple[_Noun, ...]] = {
    "support": (
        _Noun("macro", "support macro", "MAC", "its trigger conditions and the actions it applies"),
        _Noun("sla_policy", "SLA policy", "SLA", "response and resolution targets per priority"),
        _Noun("queue", "support queue", "QUE", "open ticket count, oldest ticket age and owners"),
        _Noun("escalation", "escalation", "ESC", "the reason, the escalating agent and the target team"),
        _Noun("survey_response", "satisfaction survey response", "SRV", "the score and free-text comment"),
        _Noun("agent_shift", "agent shift", "SHF", "the agent, start and end times and assigned queue"),
        _Noun("canned_reply", "canned reply", "CRP", "its title, body and usage count"),
        _Noun("incident", "incident", "INC", "severity, affected services and the timeline so far"),
    ),
    "devices": (
        _Noun("firmware_version", "firmware version", "FW", "release notes, release date and rollout state"),
        _Noun("telemetry_sample", "telemetry sample", "TEL", "the metric values recorded at that time"),
        _Noun("maintenance_window", "maintenance window", "MW", "start, end and the devices it covers"),
        _Noun("site", "site", "SITE", "address, device count and on-site contact"),
        _Noun("sensor_reading", "sensor reading", "SEN", "the sensor type, value and unit"),
        _Noun("alert", "device alert", "ALR", "severity, the triggering rule and acknowledgement state"),
        _Noun("config_profile", "configuration profile", "CFG", "the settings it applies and assigned devices"),
        _Noun("battery_report", "battery report", "BAT", "charge cycles, health percentage and temperature"),
    ),
    "entitlements": (
        _Noun("subscription", "subscription", "SUB", "plan, billing term, renewal date and seat usage"),
        _Noun("seat_assignment", "seat assignment", "SEAT", "the user, the product and assignment date"),
        _Noun("renewal_quote", "renewal quote", "QTE", "line items, discount and validity date"),
        _Noun("usage_report", "usage report", "USE", "consumption per feature for the period"),
        _Noun("contract", "contract", "CTR", "term, signed parties and covered products"),
        _Noun("feature_flag", "entitlement feature flag", "FF", "which accounts it is enabled for"),
        _Noun("trial", "product trial", "TRL", "start and end dates and conversion state"),
    ),
    "billing": (
        _Noun("invoice", "invoice", "INV", "line items, totals, due date and payment state"),
        _Noun("payment", "payment", "PAY", "amount, method type and settlement state"),
        _Noun("credit_note", "credit note", "CRN", "amount, reason and the invoice it offsets"),
        _Noun("billing_contact", "billing contact", "BCT", "name, role and preferred channel"),
        _Noun("tax_profile", "tax profile", "TAX", "jurisdiction, exemption state and rates applied"),
    ),
    "identity": (
        _Noun("user_account", "user account", "USR", "display name, status and group memberships"),
        _Noun("role_binding", "role binding", "RB", "the role, the subject and the scope"),
        _Noun("access_review", "access review", "AR", "reviewer, scope and outstanding decisions"),
        _Noun("login_event", "login event", "LOG", "time, outcome and client location"),
        _Noun("api_client", "API client", "APC", "owner, granted scopes and last use"),
    ),
    "inventory": (
        _Noun("spare_part", "spare part", "PRT", "part number, compatible models and unit cost"),
        _Noun("stock_level", "stock level", "STK", "on-hand, reserved and reorder threshold"),
        _Noun("shipment", "shipment", "SHP", "carrier, tracking state and expected delivery"),
        _Noun("return_authorization", "return authorization", "RMA", "the reason, the item and refund state"),
    ),
}

_STATES = ["open", "pending", "closed"]


def _plural(word: str) -> str:
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    if word.endswith(("s", "x", "ch", "sh")):
        return word + "es"
    return word + "s"


def _plural_snake(name: str) -> str:
    head, _, last = name.rpartition("_")
    return f"{head}_{_plural(last)}" if head else _plural(last)


def _id_prop(noun: _Noun) -> dict[str, object]:
    return {
        "type": "string",
        "description": f"{noun.human.capitalize()} id, e.g. {noun.id_prefix}-20417.",
        "pattern": rf"^{noun.id_prefix}-\d{{5}}$",
    }


def _limit() -> dict[str, object]:
    return {
        "type": "integer",
        "description": "Maximum number of results to return.",
        "minimum": 1,
        "maximum": 200,
        "default": 20,
    }


def _variants(domain: str, noun: _Noun) -> list[ToolSpec]:
    """The plausible operations on one noun."""
    plural_h = _plural(noun.human)
    id_name = f"{noun.name}_id"
    obj = {"type": "object"}
    return [
        ToolSpec(
            name=f"get_{noun.name}",
            description=f"Get one {noun.human} by id, including {noun.detail}.",
            input_schema={**obj, "properties": {id_name: _id_prop(noun)}, "required": [id_name]},
            method="GET",
            path=f"/gen/get_{noun.name}",
            domain=domain,
            generated=True,
        ),
        ToolSpec(
            name=f"list_{_plural_snake(noun.name)}",
            description=f"List {plural_h}, optionally filtered by state, newest first.",
            input_schema={
                **obj,
                "properties": {
                    "state": {
                        "type": "string",
                        "description": f"Only return {plural_h} in this state.",
                        "enum": _STATES,
                    },
                    "limit": _limit(),
                },
                "required": [],
            },
            method="GET",
            path=f"/gen/list_{_plural_snake(noun.name)}",
            domain=domain,
            generated=True,
        ),
        ToolSpec(
            name=f"search_{_plural_snake(noun.name)}",
            description=f"Search {plural_h} by free text across names, notes and references.",
            input_schema={
                **obj,
                "properties": {
                    "query": {"type": "string", "description": "Free-text search terms."},
                    "limit": _limit(),
                },
                "required": ["query"],
            },
            method="GET",
            path=f"/gen/search_{_plural_snake(noun.name)}",
            domain=domain,
            generated=True,
        ),
        ToolSpec(
            name=f"count_{_plural_snake(noun.name)}",
            description=f"Count {plural_h} in a given state. Returns a single number.",
            input_schema={
                **obj,
                "properties": {
                    "state": {
                        "type": "string",
                        "description": f"State of the {plural_h} to count.",
                        "enum": _STATES,
                    }
                },
                "required": ["state"],
            },
            method="GET",
            path=f"/gen/count_{_plural_snake(noun.name)}",
            domain=domain,
            generated=True,
        ),
    ]


def _pool() -> list[ToolSpec]:
    pool = [spec for domain, nouns in _DOMAINS.items() for n in nouns for spec in _variants(domain, n)]
    random.Random(SEED).shuffle(pool)
    return pool


def generate_tools(n: int, exclude: frozenset[str] = frozenset()) -> tuple[ToolSpec, ...]:
    """The first `n` generated tools in a fixed seeded order, skipping excluded names."""
    pool = [t for t in _pool() if t.name not in exclude]
    if n > len(pool):
        raise ValueError(f"generator can produce at most {len(pool)} tools, asked for {n}")
    return tuple(pool[:n])
