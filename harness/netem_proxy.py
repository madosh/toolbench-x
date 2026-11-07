"""Built-in latency proxy for the netem profile (runs as its own process).

Each direction delays every chunk by a one-way sample (default 10 ms ± 2.5 ms, uniform),
preserving byte order, so a request/response pair sees ~20 ms ± 5 ms RTT. A *new*
connection additionally waits one RTT sample before its first bytes move, standing in for
the TCP handshake a real network would charge (Toxiproxy's latency toxic does not).

    python -m harness.netem_proxy --listen 9000 --target 8100
"""

import argparse
import asyncio
import random
import time


class Delay:
    def __init__(self, one_way_ms: float, jitter_ms: float, seed: int) -> None:
        self.one_way_ms = one_way_ms
        self.jitter_ms = jitter_ms
        self._rng = random.Random(seed)

    def one_way(self) -> float:
        return max(0.0, self.one_way_ms + self._rng.uniform(-self.jitter_ms, self.jitter_ms)) / 1000

    def rtt(self) -> float:
        return self.one_way() + self.one_way()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, delay: Delay) -> None:
    queue: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()

    async def pump() -> None:
        last = 0.0
        while data := await reader.read(65536):
            last = max(last, time.monotonic() + delay.one_way())
            queue.put_nowait((last, data))
        queue.put_nowait((last, b""))

    async def drain() -> None:
        while True:
            release, data = await queue.get()
            wait = release - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            if not data:
                break
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()

    try:
        await asyncio.gather(pump(), drain())
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


def handler(target_host: str, target_port: int, delay: Delay):  # noqa: ANN201
    async def on_connect(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        await asyncio.sleep(delay.rtt())  # handshake stand-in for a new connection
        try:
            up_r, up_w = await asyncio.open_connection(target_host, target_port)
        except OSError:
            client_w.close()
            return
        await asyncio.gather(_pipe(client_r, up_w, delay), _pipe(up_r, client_w, delay))

    return on_connect


async def serve(listen: int, target: int, one_way_ms: float, jitter_ms: float, seed: int) -> None:
    server = await asyncio.start_server(
        handler("127.0.0.1", target, Delay(one_way_ms, jitter_ms, seed)), "127.0.0.1", listen
    )
    async with server:
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x latency proxy")
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--target", type=int, required=True)
    parser.add_argument("--one-way-ms", type=float, default=10.0)
    parser.add_argument("--jitter-ms", type=float, default=2.5)
    parser.add_argument("--seed", type=int, default=7)
    a = parser.parse_args()
    asyncio.run(serve(a.listen, a.target, a.one_way_ms, a.jitter_ms, a.seed))


if __name__ == "__main__":
    main()
