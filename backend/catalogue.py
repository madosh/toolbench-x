"""The tool catalogue: single source of truth for every arm's tool surface.

Pure data, no I/O. Every protocol surface (UTCP manual, MCP tools/list, native definitions)
is derived from these ToolSpec entries, so names, descriptions and schemas match exactly.
"""

from dataclasses import dataclass
from functools import cache
from typing import Any, Literal

HttpMethod = Literal["GET", "POST"]


@dataclass(frozen=True, eq=False)
class ToolSpec:
    """One tool: what the model sees (name, description, schema) and how HTTP reaches it.

    `eq=False` keeps identity hashing, so specs can key caches despite their dict schema.
    """

    name: str
    description: str
    input_schema: dict[str, Any]
    method: HttpMethod
    path: str
    domain: str
    consequential: bool = False
    generated: bool = False

    @property
    def path_params(self) -> tuple[str, ...]:
        """Names of `{param}` placeholders in `path`, in order."""
        out: list[str] = []
        rest = self.path
        while "{" in rest:
            start = rest.index("{") + 1
            end = rest.index("}", start)
            out.append(rest[start:end])
            rest = rest[end + 1 :]
        return tuple(out)


def _schema(props: dict[str, dict[str, Any]], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


def _id(desc: str, pattern: str) -> dict[str, Any]:
    return {"type": "string", "description": desc, "pattern": pattern}


CORE_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_articles",
        description=(
            "Search the support knowledge base for help articles matching a free-text query. "
            "Returns article ids, titles and relevance scores, best match first."
        ),
        input_schema=_schema(
            {
                "query": {"type": "string", "description": "Free-text search terms."},
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of articles to return.",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 5,
                },
            },
            ["query"],
        ),
        method="GET",
        path="/support/articles",
        domain="support",
    ),
    ToolSpec(
        name="get_ticket",
        description=(
            "Fetch one support ticket by its id, including status, priority, assignee and the customer it belongs to."
        ),
        input_schema=_schema({"ticket_id": _id("Ticket id, e.g. TCK-004211.", r"^TCK-\d{6}$")}, ["ticket_id"]),
        method="GET",
        path="/support/tickets/{ticket_id}",
        domain="support",
    ),
    ToolSpec(
        name="create_ticket",
        description=(
            "Open a new support ticket for a customer. Use when the customer reports a problem "
            "that is not already tracked."
        ),
        input_schema=_schema(
            {
                "customer_id": _id("Customer account id, e.g. CUS-10442.", r"^CUS-\d{5}$"),
                "subject": {"type": "string", "description": "One-line summary of the problem."},
                "priority": {
                    "type": "string",
                    "description": "Ticket priority.",
                    "enum": ["low", "normal", "high", "urgent"],
                },
            },
            ["customer_id", "subject", "priority"],
        ),
        method="POST",
        path="/support/tickets",
        domain="support",
        consequential=True,
    ),
    ToolSpec(
        name="get_device_status",
        description=(
            "Get the live status of one managed device: online state, firmware version, last "
            "check-in time and open alerts."
        ),
        input_schema=_schema({"device_id": _id("Device id, e.g. DEV-88213.", r"^DEV-\d{5}$")}, ["device_id"]),
        method="GET",
        path="/devices/{device_id}/status",
        domain="devices",
    ),
    ToolSpec(
        name="list_devices",
        description=(
            "List managed devices at a site, optionally filtered by online state. Returns "
            "device ids, models and states."
        ),
        input_schema=_schema(
            {
                "site_id": _id("Site id, e.g. SITE-031.", r"^SITE-\d{3}$"),
                "state": {
                    "type": "string",
                    "description": "Only return devices in this state.",
                    "enum": ["online", "offline", "degraded"],
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of devices to return.",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 25,
                },
            },
            ["site_id"],
        ),
        method="GET",
        path="/devices",
        domain="devices",
    ),
    ToolSpec(
        name="send_command",
        description=(
            "Send a remote command to one managed device. Commands run asynchronously; the "
            "result carries a command id to poll."
        ),
        input_schema=_schema(
            {
                "device_id": _id("Device id, e.g. DEV-88213.", r"^DEV-\d{5}$"),
                "command": {
                    "type": "string",
                    "description": "Command to run on the device.",
                    "enum": ["ping", "reboot", "collect_logs", "factory_reset"],
                },
            },
            ["device_id", "command"],
        ),
        method="POST",
        path="/devices/{device_id}/commands",
        domain="devices",
        consequential=True,
    ),
    ToolSpec(
        name="get_license",
        description=(
            "Look up a software license by its key: product, edition, seat count, owning account and expiry date."
        ),
        input_schema=_schema(
            {"license_key": _id("License key, e.g. LIC-7F3A-22QK.", r"^LIC-[0-9A-Z]{4}-[0-9A-Z]{4}$")},
            ["license_key"],
        ),
        method="GET",
        path="/entitlements/licenses/{license_key}",
        domain="entitlements",
    ),
    ToolSpec(
        name="check_warranty",
        description=(
            "Check warranty coverage for a hardware serial number: coverage level, start and "
            "end dates, and whether on-site service is included."
        ),
        input_schema=_schema(
            {"serial_number": _id("Hardware serial number, e.g. SN-4410982.", r"^SN-\d{7}$")},
            ["serial_number"],
        ),
        method="GET",
        path="/entitlements/warranty/{serial_number}",
        domain="entitlements",
    ),
    ToolSpec(
        name="transfer_license",
        description=(
            "Transfer a license to a different customer account. This is a consequential, "
            "hard-to-reverse write and requires an approval id from a human approver."
        ),
        input_schema=_schema(
            {
                "license_key": _id("License key, e.g. LIC-7F3A-22QK.", r"^LIC-[0-9A-Z]{4}-[0-9A-Z]{4}$"),
                "target_account": _id("Receiving customer account id.", r"^CUS-\d{5}$"),
                "approval_id": _id("Approval id issued by a human approver.", r"^APR-\d{6}$"),
            },
            ["license_key", "target_account"],
        ),
        method="POST",
        path="/entitlements/licenses/{license_key}/transfer",
        domain="entitlements",
        consequential=True,
    ),
)

CATALOGUE_SIZES: tuple[int, ...] = (10, 40, 150)


@cache
def catalogue(size: int = 10) -> tuple[ToolSpec, ...]:
    """Core tools padded with generated tools up to `size` (deterministic)."""
    from backend.generator import generate_tools

    if size < len(CORE_TOOLS):
        raise ValueError(f"catalogue size must be >= {len(CORE_TOOLS)}, got {size}")
    taken = {t.name for t in CORE_TOOLS}
    return CORE_TOOLS + generate_tools(size - len(CORE_TOOLS), exclude=frozenset(taken))


def by_name(size: int = 10) -> dict[str, ToolSpec]:
    """Catalogue indexed by tool name."""
    return {t.name: t for t in catalogue(size)}
