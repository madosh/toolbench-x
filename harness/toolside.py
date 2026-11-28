"""Run the tool side of the lab on its own machine, for runs across a real network.

On the tool machine (servers, gateway, sidecar, nginx and the backend, as in `netem-remote`):

    python -m harness.toolside --public-host 10.10.0.2 --manifest toolside.json [--tls]

It starts every lab server listening on all interfaces, writes a manifest with each server's
address as the agent's machine sees it (and the run's test CA, with --tls), and keeps them running
until stopped. Copy the manifest to the agent's machine and run the benchmark there:

    python -m harness.bench --profile local --remote-tools toolside.json [--tls] ...

The agent's machine starts only the clients (and A3's stdio server, which is local by definition
and reaches the backend across the network, as in `netem-remote`). Nothing is simulated: every
round trip, handshake and new connection crosses the network between the two machines.
"""

import argparse
import json
import signal
import tempfile
import threading
from pathlib import Path

from harness import nginx as lab_nginx
from harness.lab import Lab


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="toolbench-x tool side for runs across a real network")
    parser.add_argument("--public-host", required=True, help="this machine's address as the agent's machine sees it")
    parser.add_argument("--manifest", type=Path, required=True, help="where to write the manifest")
    parser.add_argument("--tls", action="store_true", help="every server serves HTTPS (test CA for this run)")
    parser.add_argument("--size", type=int, default=10, help="catalogue size")
    args = parser.parse_args(argv)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with tempfile.TemporaryDirectory(prefix="tbx-toolside-") as work:
        lab = Lab(
            Path(work),
            size=args.size,
            tls=args.tls,
            json_mcp=True,
            hl_mcp=True,
            legacy_mcp=True,
            nginx=lab_nginx.binary() is not None,
            public_host=args.public_host,
        )
        with lab:
            args.manifest.write_text(json.dumps(lab.manifest(), indent=2))
            print(f"tool side up; manifest at {args.manifest}", flush=True)
            stop.wait()


if __name__ == "__main__":
    main()
