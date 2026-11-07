"""FastAPI fake backend: deterministic tool endpoints plus run controls.

Tool endpoints are generated from the catalogue. Responses come from `backend.payloads`
(pure). The only non-deterministic behaviour is the injected latency jitter, by design.
"""

import asyncio
import json
import random
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from backend.catalogue import ToolSpec, catalogue
from backend.http_shape import canonical_bytes, coerce_args
from backend.payloads import Payload, render
from backend.utcp_manual import build_manual

Fault = Literal["none", "timeout", "5xx", "malformed", "drift"]
JSON = "application/json"


@dataclass(frozen=True)
class Controls:
    latency_ms: float = 0.0
    jitter_ms: float = 0.0
    payload: Payload = "small"
    fault: Fault = "none"
    timeout_s: float = 30.0


def _drift(body: bytes) -> bytes:
    """Schema drift: rename the first top-level field (e.g. ticket_id -> ticketId)."""
    obj = json.loads(body)
    key = sorted(k for k in obj if k != "history")[0]
    head, *rest = key.split("_")
    obj[head + "".join(p.capitalize() for p in rest) + ("" if rest else "V2")] = obj.pop(key)
    return canonical_bytes(obj)


async def _apply_fault(controls: Controls, body: bytes) -> Response:
    match controls.fault:
        case "timeout":
            await asyncio.sleep(controls.timeout_s)
            return Response(body, media_type=JSON)
        case "5xx":
            return Response(canonical_bytes({"error": "unavailable"}), status_code=503, media_type=JSON)
        case "malformed":
            return Response(body[: max(1, len(body) // 2)], media_type=JSON)
        case "drift":
            return Response(_drift(body), media_type=JSON)
        case _:
            return Response(body, media_type=JSON)


def _missing(spec: ToolSpec, args: dict[str, Any]) -> list[str]:
    return [k for k in spec.input_schema.get("required", []) if k not in args]


def _tool_endpoint(spec: ToolSpec, jitter: random.Random):  # noqa: ANN202 - FastAPI handler factory
    async def handler(request: Request) -> Response:
        controls: Controls = request.app.state.controls
        args = coerce_args(spec, {**request.path_params, **dict(request.query_params)})
        if missing := _missing(spec, args):
            return JSONResponse({"error": "missing_argument", "missing": missing}, status_code=422)
        delay = controls.latency_ms + jitter.uniform(-controls.jitter_ms, controls.jitter_ms)
        if delay > 0:
            await asyncio.sleep(delay / 1000)
        return await _apply_fault(controls, render(spec, args, controls.payload))

    return handler


def create_app(size: int = 10, controls: Controls | None = None, jitter_seed: int = 0) -> FastAPI:
    app = FastAPI(title="toolbench-x backend", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.controls = controls or Controls()
    app.state.size = size
    jitter = random.Random(jitter_seed)

    for spec in catalogue(size):
        app.add_api_route(spec.path, _tool_endpoint(spec, jitter), methods=[spec.method])

    @app.get("/utcp")
    async def utcp_manual(request: Request) -> Response:
        return Response(canonical_bytes(build_manual(str(request.base_url), size)), media_type=JSON)

    @app.get("/_health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/_control")
    async def get_control(request: Request) -> dict[str, Any]:
        return asdict(request.app.state.controls)

    @app.post("/_control")
    async def set_control(request: Request) -> dict[str, Any]:
        update = await request.json()
        request.app.state.controls = replace(request.app.state.controls, **update)
        return asdict(request.app.state.controls)

    return app
