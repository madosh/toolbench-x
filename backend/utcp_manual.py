"""The UTCP manual for a catalogue, as served at GET /utcp."""

import importlib.metadata
from typing import Any

from backend.catalogue import ToolSpec, catalogue

MANUAL_VERSION = "0.1.0"


def tool_entry(spec: ToolSpec, base_url: str) -> dict[str, Any]:
    """One UTCP tool with an HTTP call template; arguments map to path + query params."""
    return {
        "name": spec.name,
        "description": spec.description,
        "inputs": spec.input_schema,
        "tool_call_template": {
            "name": "tbx",
            "call_template_type": "http",
            "http_method": spec.method,
            "url": base_url.rstrip("/") + spec.path,
            "content_type": "application/json",
            "body_field": None,
        },
    }


def build_manual(base_url: str, size: int) -> dict[str, Any]:
    return {
        "utcp_version": importlib.metadata.version("utcp"),
        "manual_version": MANUAL_VERSION,
        "tools": [tool_entry(spec, base_url) for spec in catalogue(size)],
    }
