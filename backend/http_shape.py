"""How a tool call maps onto HTTP, shared by the backend, A0, the MCP server and the sidecar.

Every argument is either a path parameter or a query parameter (see SPEC §5), so the one
mapping below is also exactly what UTCP's HTTP call template does.
"""

import json
import re
from dataclasses import dataclass
from functools import cache
from typing import Any
from urllib.parse import quote

from backend.catalogue import ToolSpec, catalogue


def canonical_dumps(value: Any) -> str:
    """Canonical JSON: sorted keys, compact separators, UTF-8 kept as is."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_bytes(value: Any) -> bytes:
    return canonical_dumps(value).encode("utf-8")


@dataclass(frozen=True)
class HttpRequest:
    method: str
    path: str
    query: dict[str, str]


def _as_query_value(value: Any) -> str:
    if isinstance(value, bool):
        raise TypeError("boolean arguments are not used in this catalogue")
    return str(value)


def build_request(spec: ToolSpec, args: dict[str, Any]) -> HttpRequest:
    """Path params substituted (URL-encoded), everything else as query params."""
    path = spec.path
    remaining = dict(args)
    for name in spec.path_params:
        if name not in remaining:
            raise ValueError(f"{spec.name}: missing path parameter {name!r}")
        path = path.replace("{" + name + "}", quote(str(remaining.pop(name)), safe=""))
    return HttpRequest(spec.method, path, {k: _as_query_value(v) for k, v in remaining.items()})


def coerce_args(spec: ToolSpec, raw: dict[str, str]) -> dict[str, Any]:
    """Turn string path/query values back into the schema's types (integers only here)."""
    props: dict[str, Any] = spec.input_schema.get("properties", {})
    out: dict[str, Any] = {}
    for key, value in raw.items():
        kind = props.get(key, {}).get("type")
        if kind == "integer":
            try:
                out[key] = int(value)
            except ValueError:
                out[key] = value
        else:
            out[key] = value
    return out


@dataclass(frozen=True)
class _Route:
    spec: ToolSpec
    pattern: re.Pattern[str]


@cache
def _routes(size: int) -> tuple[_Route, ...]:
    routes = []
    for spec in catalogue(size):
        regex = re.sub(r"\\\{([a-z_]+)\\\}", r"(?P<\1>[^/]+)", re.escape(spec.path))
        routes.append(_Route(spec, re.compile(f"^{regex}$")))
    return tuple(routes)


def match_route(method: str, path: str, size: int) -> tuple[ToolSpec, dict[str, str]] | None:
    """Find the tool a request targets, with its (still URL-decoded by the server) path params."""
    for route in _routes(size):
        if route.spec.method != method:
            continue
        m = route.pattern.match(path)
        if m:
            return route.spec, m.groupdict()
    return None
