"""Capture middleware for lab servers: record the next armed request(s), byte for byte.

The harness arms a server with `POST /_tbx/capture {"block": n, "count": k}` before a block's
untimed probe call; the middleware answers that request itself (204) and records the next `k`
requests that can be tool calls, then disarms. Unarmed, every request passes straight through and
the response bytes are untouched. Records go to `<out_file>` as one JSON line each.

`new_connection` is true the first time a client address (host, port) is seen: one TCP connection
keeps its port while open. The last `_SEEN_LIMIT` addresses are remembered.
"""

import json
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTROL_PATH = "/_tbx/capture"
BODY_LIMIT = 16_384
REDACTED_HEADERS = frozenset({"authorization", "cookie"})
_SEEN_LIMIT = 4096


def _headers(raw: list[tuple[bytes, bytes]]) -> list[list[str]]:
    out = []
    for k, v in raw:
        name = k.decode("latin-1").lower()
        out.append([name, "[redacted]" if name in REDACTED_HEADERS else v.decode("latin-1")])
    return out


class _Body:
    def __init__(self) -> None:
        self.kept = bytearray()
        self.size = 0

    def add(self, chunk: bytes) -> None:
        self.size += len(chunk)
        room = BODY_LIMIT - len(self.kept)
        if room > 0:
            self.kept += chunk[:room]

    def to_dict(self) -> dict[str, Any]:
        return {
            "body": bytes(self.kept).decode("utf-8", errors="replace"),
            "bytes": self.size,
            "truncated": self.size > len(self.kept),
        }


class CaptureMiddleware:
    def __init__(self, app: ASGIApp, role: str, out_file: Path) -> None:
        self.app = app
        self.role = role
        self.out_file = out_file
        self._armed = 0
        self._block = -1
        self._seen: OrderedDict[tuple[str, int], None] = OrderedDict()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] == CONTROL_PATH and scope["method"] == "POST":
            await self._control(receive, send)
            return
        new_connection = self._mark(scope)
        if self._armed <= 0 or not self._capturable(scope):
            await self.app(scope, receive, send)
            return
        self._armed -= 1
        await self._record(scope, receive, send, self._block, new_connection)

    def _mark(self, scope: Scope) -> bool:
        client = scope.get("client")
        if not client:
            return True
        key = (str(client[0]), int(client[1]))
        if key in self._seen:
            self._seen.move_to_end(key)
            return False
        self._seen[key] = None
        if len(self._seen) > _SEEN_LIMIT:
            self._seen.popitem(last=False)
        return True

    @staticmethod
    def _capturable(scope: Scope) -> bool:
        method, path = scope["method"], scope["path"]
        if method == "DELETE" or path.startswith("/_"):
            return False
        accept = dict(scope["headers"]).get(b"accept", b"")
        return not (method == "GET" and b"text/event-stream" in accept)

    async def _control(self, receive: Receive, send: Send) -> None:
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        spec = json.loads(body or b"{}")
        self._block = int(spec.get("block", -1))
        self._armed = int(spec.get("count", 1))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def _record(self, scope: Scope, receive: Receive, send: Send, block: int, new_connection: bool) -> None:
        start = time.perf_counter()
        request, response = _Body(), _Body()
        status, response_headers = 0, []

        async def tee_receive() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                request.add(message.get("body", b""))
            return message

        async def tee_send(message: Message) -> None:
            nonlocal status, response_headers
            if message["type"] == "http.response.start":
                status, response_headers = message["status"], message.get("headers", [])
            elif message["type"] == "http.response.body":
                response.add(message.get("body", b""))
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                self._write(scope, block, new_connection, start, request, status, response_headers, response)

        await self.app(scope, tee_receive, tee_send)

    def _write(
        self,
        scope: Scope,
        block: int,
        new_connection: bool,
        start: float,
        request: _Body,
        status: int,
        response_headers: list[tuple[bytes, bytes]],
        response: _Body,
    ) -> None:
        client = scope.get("client") or ("", 0)
        record = {
            "block": block,
            "role": self.role,
            "t": time.time(),
            "method": scope["method"],
            "path": scope["path"],
            "query": scope.get("query_string", b"").decode("latin-1"),
            "scheme": scope.get("scheme", "http"),
            "client": f"{client[0]}:{client[1]}",
            "new_connection": new_connection,
            "server_ms": (time.perf_counter() - start) * 1000,
            "request": {"headers": _headers(scope["headers"]), **request.to_dict()},
            "response": {"status": status, "headers": _headers(response_headers), **response.to_dict()},
        }
        self.out_file.parent.mkdir(parents=True, exist_ok=True)
        with self.out_file.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record) + "\n")
