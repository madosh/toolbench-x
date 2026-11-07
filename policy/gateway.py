"""A5 — thin MCP gateway: route on Mcp-Method / Mcp-Name, apply policy, audit, forward.

python -m policy.gateway --port 8300 --upstream http://127.0.0.1:8200/mcp --audit audit.jsonl
"""

import json
from typing import Any

import uvicorn
from mcp.shared.inbound import MCP_METHOD_HEADER, MCP_NAME_HEADER, decode_header_value
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from policy.audit import AuditLog
from policy.engine import DEFAULT_POLICY, Policy, decide, load_policy
from policy.proxy_common import POLICY_DENIED_CODE, Upstream, forward_headers, proxy_args


def _denied(request_id: Any, rule: str) -> JSONResponse:
    return JSONResponse(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": POLICY_DENIED_CODE, "message": "policy_denied", "data": {"rule": rule}},
        }
    )


def create_gateway(upstream_url: str, policy: Policy, audit: AuditLog) -> Starlette:
    upstream = Upstream(upstream_url)

    async def handle(request: Request) -> Response:
        body = await request.body()
        if request.headers.get(MCP_METHOD_HEADER) == "tools/call":
            # Tool identity from the routing header (no body parse needed for the allowlist);
            # the upstream server rejects a header that disagrees with the body (HEADER_MISMATCH).
            tool = decode_header_value(request.headers.get(MCP_NAME_HEADER)) or ""
            message = json.loads(body)
            args = (message.get("params") or {}).get("arguments") or {}
            decision = decide(policy, tool, args)
            audit.record(tool, args, decision)
            if not decision.allowed:
                return _denied(message.get("id"), decision.rule)
        resp = await upstream.client.request(
            request.method, upstream.base_url, headers=forward_headers(request.headers), content=body
        )
        return Response(resp.content, status_code=resp.status_code, headers=forward_headers(resp.headers))

    return Starlette(routes=[Route("/mcp", handle, methods=["GET", "POST", "DELETE"])])


def main() -> None:
    args = proxy_args("toolbench-x MCP gateway (A5)")
    policy = load_policy(args.policy or DEFAULT_POLICY)
    app = create_gateway(args.upstream, policy, AuditLog(args.audit, "A5"))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
