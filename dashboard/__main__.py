"""`python -m dashboard [--results results] [--port 8790]` — watch toolbench-x runs live.

Bound to 127.0.0.1 only. On a VM, open it through `ssh -L 8790:127.0.0.1:8790 <vm>`.
"""

import argparse
from pathlib import Path

import uvicorn

from dashboard.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x live dashboard")
    parser.add_argument("--results", type=Path, default=REPO_ROOT / "results")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    print(f"toolbench-x dashboard on http://127.0.0.1:{args.port} (results: {args.results})", flush=True)
    uvicorn.run(create_app(args.results), host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
