"""`python -m backend --port 8100 --size 10` — run the fake backend under uvicorn."""

import argparse

from backend.app import create_app
from harness.serving import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x fake backend")
    parser.add_argument("--host", default=None, help="default: TBX_BIND_HOST or 127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--size", type=int, default=10, help="catalogue size")
    args = parser.parse_args()
    serve(create_app(args.size), args.port, args.host)


if __name__ == "__main__":
    main()
