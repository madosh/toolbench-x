"""How every lab server is run: uvicorn on loopback, quiet, with a keep-alive longer than any client's.

uvicorn closes an idle connection after `timeout_keep_alive` seconds (default 5). httpx and
httpx2 expire idle pooled connections after 5 s too, and aiohttp after 15 s. With the server's
timeout at or below the client's, a client can send on a connection at the moment the server
closes it, and the call fails with `RemoteProtocolError` / `ReadError`. In the MCP SDK client that
error is raised in a background task and ends the whole run (METHODOLOGY, "Configuration per
arm"). A server timeout above every client's expiry means the client always drops an idle
connection first, so the race cannot happen. It changes only how long an idle connection lives:
each block's warm-up re-establishes connections before anything is timed.

With `--tls` the lab sets the certificate environment variables (`harness/tls.py`) and every
server started through `serve` speaks HTTPS.
"""

import os
from pathlib import Path
from typing import Any

import uvicorn

from harness.capture import CaptureMiddleware
from harness.tls import server_files

CAPTURE_DIR_ENV = "TBX_CAPTURE_DIR"
CAPTURE_ROLE_ENV = "TBX_CAPTURE_ROLE"

SERVER_KEEP_ALIVE_S = 30


def serve(app: Any, port: int, host: str = "127.0.0.1") -> None:
    capture_dir, role = os.environ.get(CAPTURE_DIR_ENV), os.environ.get(CAPTURE_ROLE_ENV)
    if capture_dir and role:
        app = CaptureMiddleware(app, role=role, out_file=Path(capture_dir) / f"{role}.jsonl")
    tls = server_files()
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
        timeout_keep_alive=SERVER_KEEP_ALIVE_S,
        ssl_certfile=tls[0] if tls else None,
        ssl_keyfile=tls[1] if tls else None,
    )
