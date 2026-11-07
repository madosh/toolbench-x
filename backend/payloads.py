"""Deterministic response bodies: a pure function of (tool, arguments, payload profile).

A seeded PRNG derived from the call itself fills plausible values, and a `history` list pads
each body to its profile's target size. No clock, no global state.
"""

import hashlib
import json
import random
from functools import lru_cache
from typing import Any, Literal

from backend.catalogue import ToolSpec
from backend.http_shape import canonical_dumps

Payload = Literal["small", "medium", "large"]
PAYLOAD_TARGET_BYTES: dict[str, int] = {"small": 200, "medium": 5_000, "large": 100_000}

_WORDS = [
    "account",
    "billing",
    "cable",
    "check",
    "config",
    "customer",
    "device",
    "dock",
    "driver",
    "error",
    "escalate",
    "firmware",
    "gateway",
    "handset",
    "install",
    "laptop",
    "license",
    "login",
    "monitor",
    "network",
    "offline",
    "order",
    "patch",
    "portal",
    "printer",
    "queue",
    "reboot",
    "renew",
    "replace",
    "request",
    "reset",
    "router",
    "seat",
    "sensor",
    "serial",
    "shipment",
    "site",
    "software",
    "status",
    "subscription",
    "sync",
    "team",
    "ticket",
    "token",
    "transfer",
    "update",
    "upgrade",
    "user",
    "vpn",
    "warranty",
    "wireless",
]
_EVENTS = ("created", "assigned", "commented", "updated", "escalated", "acknowledged", "synced")


def _rng(spec: ToolSpec, args: dict[str, Any]) -> random.Random:
    digest = hashlib.sha256(f"{spec.name}|{canonical_dumps(args)}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _ref(rng: random.Random, prefix: str, digits: int) -> str:
    return f"{prefix}-{rng.randrange(10**digits):0{digits}d}"


def _date(rng: random.Random) -> str:
    return f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"


def _words(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(_WORDS) for _ in range(n))


def _base(spec: ToolSpec, args: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """The tool-specific part of the body, before padding."""
    match spec.name:
        case "search_articles":
            n = min(int(args.get("limit", 5)), 3)
            return {
                "query": args["query"],
                "results": [
                    {"id": _ref(rng, "KB", 5), "title": _words(rng, 4), "score": rng.randint(50, 99)} for _ in range(n)
                ],
            }
        case "get_ticket":
            return {
                "ticket_id": args["ticket_id"],
                "status": rng.choice(["open", "pending", "solved"]),
                "priority": rng.choice(["low", "normal", "high"]),
                "customer_id": _ref(rng, "CUS", 5),
            }
        case "create_ticket":
            return {"ticket_id": _ref(rng, "TCK", 6), "status": "open", "priority": args["priority"]}
        case "get_device_status":
            return {
                "device_id": args["device_id"],
                "online": rng.choice(["online", "offline", "degraded"]),
                "firmware": f"{rng.randint(1, 9)}.{rng.randint(0, 20)}.{rng.randint(0, 99)}",
                "last_checkin": _date(rng),
            }
        case "list_devices":
            n = min(int(args.get("limit", 25)), 3)
            return {
                "site_id": args["site_id"],
                "devices": [{"device_id": _ref(rng, "DEV", 5), "state": args.get("state", "online")} for _ in range(n)],
            }
        case "send_command":
            return {"device_id": args["device_id"], "command_id": _ref(rng, "CMD", 6), "accepted": "yes"}
        case "get_license":
            return {
                "license_key": args["license_key"],
                "product": rng.choice(["Fleet Manager", "Field Assist", "Insight Suite"]),
                "seats": rng.randint(5, 500),
                "expires": _date(rng),
            }
        case "check_warranty":
            return {
                "serial_number": args["serial_number"],
                "coverage": rng.choice(["basic", "extended", "premium"]),
                "ends": _date(rng),
            }
        case "transfer_license":
            return {"license_key": args["license_key"], "transfer_id": _ref(rng, "TRF", 6), "state": "pending"}
        case _:
            return {"tool": spec.name, "id": _ref(rng, "REF", 6), "summary": _words(rng, 6)}


def _history_entry(rng: random.Random) -> dict[str, Any]:
    return {"at": _date(rng), "event": rng.choice(_EVENTS), "note": _words(rng, 8)}


def _pad(body: dict[str, Any], rng: random.Random, target: int) -> dict[str, Any]:
    history: list[dict[str, Any]] = []
    body = {**body, "history": history}
    size = len(canonical_dumps(body).encode())
    while size < target:
        entry = _history_entry(rng)
        history.append(entry)
        size += len(canonical_dumps(entry).encode()) + (1 if len(history) > 1 else 0)
    return body


@lru_cache(maxsize=4096)
def _render(spec: ToolSpec, args_json: str, payload: Payload) -> bytes:
    args = json.loads(args_json)
    rng = _rng(spec, args)
    body = _pad(_base(spec, args, rng), rng, PAYLOAD_TARGET_BYTES[payload])
    return canonical_dumps(body).encode()


def render(spec: ToolSpec, args: dict[str, Any], payload: Payload) -> bytes:
    """Canonical JSON bytes of the response for this call (cached; pure)."""
    return _render(spec, canonical_dumps(args), payload)
