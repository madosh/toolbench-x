"""Model-facing adapters: every arm's tools in one provider shape {name, description, input_schema}."""

import re
from typing import Any

from backend.catalogue import catalogue

UTCP_MANUAL_NAME = "tbx"


def model_tool(name: str, description: str, input_schema: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "input_schema": input_schema}


def provider_safe(name: str) -> str:
    """Provider tool names allow [a-zA-Z0-9_-]; UTCP's `manual.tool` dot becomes `__`."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name.replace(".", "__"))


def from_provider_name(name: str) -> str:
    """Inverse of `provider_safe` for UTCP names (`tbx__get_ticket` -> `tbx.get_ticket`)."""
    return name.replace("__", ".", 1)


def native_tools(size: int) -> list[dict[str, Any]]:
    """A0: definitions straight from the catalogue, no protocol in between."""
    return [model_tool(s.name, s.description, s.input_schema) for s in catalogue(size)]
