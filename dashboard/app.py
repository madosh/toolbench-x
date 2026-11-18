"""The dashboard web app: one static page plus three JSON/SSE endpoints over a results folder."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route

from dashboard.runs import hops, list_runs, read_lines, resolve_run

PAGE = Path(__file__).with_name("page.html")
POLL_S = 0.5


def create_app(results: Path, clock: Callable[[], float] = time.time) -> Starlette:
    def run_dir_or_error(request: Request) -> Path | Response:
        run_id = request.query_params.get("run", "")
        try:
            return resolve_run(results, run_id)
        except ValueError:
            return PlainTextResponse("bad run id", status_code=400)
        except FileNotFoundError:
            return PlainTextResponse("no such run", status_code=404)

    async def page(_: Request) -> Response:
        if not PAGE.exists():
            return PlainTextResponse("page not built", status_code=404)
        return FileResponse(PAGE, media_type="text/html")

    async def runs(_: Request) -> JSONResponse:
        return JSONResponse([asdict(r) for r in list_runs(results, clock())])

    async def events(request: Request) -> Response:
        run_dir = run_dir_or_error(request)
        if isinstance(run_dir, Response):
            return run_dir
        log = run_dir / "live.jsonl"
        if not log.exists():
            return PlainTextResponse("this run has no live log", status_code=404)

        async def stream() -> AsyncIterator[str]:
            offset = 0
            while True:
                batch, offset = read_lines(log, offset)
                for event in batch:
                    yield f"data: {json.dumps(event)}\n\n"
                    if event.get("type") in ("done", "failed"):
                        return
                if await request.is_disconnected():
                    return
                yield ": keep-alive\n\n"
                await asyncio.sleep(POLL_S)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    async def sample(request: Request) -> Response:
        run_dir = run_dir_or_error(request)
        if isinstance(run_dir, Response):
            return run_dir
        try:
            block = int(request.query_params["block"])
            arm = request.query_params["arm"]
        except (KeyError, ValueError):
            return PlainTextResponse("block and arm are required", status_code=400)
        return JSONResponse(hops(run_dir, block, arm))

    return Starlette(
        routes=[
            Route("/", page),
            Route("/api/runs", runs),
            Route("/api/events", events),
            Route("/api/sample", sample),
        ]
    )
