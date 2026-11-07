"""A6 — UTCP policy sidecar: serve a rewritten manual, apply policy, audit, forward.

python -m policy.sidecar --port 8400 --upstream http://127.0.0.1:8100 --audit audit.jsonl
"""

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from backend.http_shape import canonical_bytes, coerce_args, match_route
from policy.audit import AuditLog
from policy.engine import DEFAULT_POLICY, Policy, decide, load_policy
from policy.proxy_common import Upstream, forward_headers, proxy_args


def create_sidecar(upstream_url: str, policy: Policy, audit: AuditLog, size: int) -> Starlette:
    upstream = Upstream(upstream_url)

    async def manual(request: Request) -> Response:
        """The backend's own manual with every call-template URL pointed at this sidecar."""
        doc = (await upstream.client.get(upstream.base_url + "/utcp")).json()
        own = str(request.base_url).rstrip("/")
        for tool in doc["tools"]:
            template = tool["tool_call_template"]
            template["url"] = own + template["url"].removeprefix(upstream.base_url)
        return Response(canonical_bytes(doc), media_type="application/json")

    async def handle(request: Request) -> Response:
        matched = match_route(request.method, request.url.path, size)
        if matched is None:
            return JSONResponse({"error": "policy_denied", "rule": "unknown_route"}, status_code=403)
        spec, path_params = matched
        args = coerce_args(spec, {**path_params, **dict(request.query_params)})
        decision = decide(policy, spec.name, args)
        audit.record(spec.name, args, decision)
        if not decision.allowed:
            return JSONResponse({"error": "policy_denied", "rule": decision.rule}, status_code=403)
        resp = await upstream.client.request(
            request.method,
            upstream.base_url + request.url.path,
            params=request.url.query,
            headers=forward_headers(request.headers),
            content=await request.body(),
        )
        return Response(resp.content, status_code=resp.status_code, headers=forward_headers(resp.headers))

    return Starlette(
        routes=[
            Route("/utcp", manual, methods=["GET"]),
            Route("/{path:path}", handle, methods=["GET", "POST"]),
        ]
    )


def main() -> None:
    args = proxy_args("toolbench-x UTCP policy sidecar (A6)")
    policy = load_policy(args.policy or DEFAULT_POLICY)
    app = create_sidecar(args.upstream, policy, AuditLog(args.audit, "A6"), args.size)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
