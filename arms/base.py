"""The common Arm contract: setup / call / teardown, plus the tool surface for RQ2/RQ3."""

from dataclasses import dataclass, field
from typing import Any, Protocol


class ToolDenied(Exception):  # noqa: N818 - a policy outcome, not a malfunction
    """The policy layer (A5 gateway / A6 sidecar) refused the call."""


class ToolFailed(Exception):  # noqa: N818
    """The call reached the tool but did not return a usable result."""


@dataclass(frozen=True)
class Endpoints:
    """Where each arm's server side lives for one lab instance."""

    backend_url: str  # what clients use to reach the backend (through netem when enabled)
    mcp_url: str = ""  # A4: Streamable HTTP MCP server
    gateway_url: str = ""  # A5: gateway in front of the MCP server
    sidecar_url: str = ""  # A6: policy sidecar in front of the backend
    mcp_json_url: str = ""  # A4j (sensitivity): MCP server with json_response=True
    mcp_hl_url: str = ""  # A4h (sensitivity): MCP server built on the high-level MCPServer
    mcp_legacy_url: str = ""  # A4l (sensitivity): stateful MCP server for handshake-era clients
    nginx_url: str = ""  # A1n/A4n (sensitivity): nginx in front of the backend and A4's MCP server
    catalogue_size: int = 10
    env: dict[str, str] = field(default_factory=dict)  # extra env for child processes (A3)


@dataclass(frozen=True)
class Surface:
    """What an arm puts in front of a model.

    `discovery` is the serialised discovery payload the client receives (UTCP manual or MCP
    tools/list result); `model_tools` is the provider-shaped list its adapter produces.
    """

    discovery: str
    model_tools: list[dict[str, Any]]


class Arm(Protocol):
    name: str

    async def setup(self) -> None: ...

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        """Call `tool` and return the decoded JSON value. Raises ToolDenied / ToolFailed."""
        ...

    async def surface(self) -> Surface: ...

    async def teardown(self) -> None: ...

    def server_pids(self) -> dict[str, int]:
        """Server-side processes this arm owns itself (e.g. the A3 stdio child)."""
        ...
