"""`python -m backend --port 8100 --size 10` — run the fake backend under uvicorn."""

import argparse

import uvicorn

from backend.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x fake backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--size", type=int, default=10, help="catalogue size")
    args = parser.parse_args()
    uvicorn.run(create_app(args.size), host=args.host, port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
