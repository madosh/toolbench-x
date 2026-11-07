"""Equalise logging cost across arms.

`utcp` and `utcp_http` call `logging.basicConfig(level=INFO)` at import time, which turns on
per-request INFO logging for *every* HTTP library in the process (httpx, httpx2, aiohttp).
That would charge every arm sharing the harness process for log formatting and I/O. We reset
the root logger and the libraries' loggers to WARNING for all arms alike (METHODOLOGY,
"Configuration per arm").
"""

import logging

LIBRARY_LOGGERS = ("httpx", "httpx2", "httpcore", "aiohttp", "utcp", "utcp_http", "mcp", "uvicorn")


def quiet_logging() -> None:
    logging.getLogger().setLevel(logging.WARNING)
    for name in LIBRARY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
