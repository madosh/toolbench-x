"""Background RSS sampler for server processes during a block (METHODOLOGY M8)."""

import contextlib
import threading
from dataclasses import dataclass

import psutil

SAMPLE_INTERVAL_S = 0.1


@dataclass(frozen=True)
class RssStat:
    role: str
    pid: int
    mean_bytes: float
    max_bytes: int
    samples: int


class RssSampler:
    def __init__(self, pids: dict[str, int], interval_s: float = SAMPLE_INTERVAL_S) -> None:
        self._procs = {role: psutil.Process(pid) for role, pid in pids.items()}
        self._pids = pids
        self._interval = interval_s
        self._samples: dict[str, list[int]] = {role: [] for role in pids}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _sample(self) -> None:
        for role, proc in self._procs.items():
            with contextlib.suppress(psutil.Error):  # a process may exit between samples
                self._samples[role].append(proc.memory_info().rss)

    def _loop(self) -> None:
        self._sample()
        while not self._stop.wait(self._interval):
            self._sample()

    def __enter__(self) -> "RssSampler":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()
        self._sample()

    def stats(self) -> list[RssStat]:
        out = []
        for role, values in self._samples.items():
            if values:
                out.append(RssStat(role, self._pids[role], sum(values) / len(values), max(values), len(values)))
        return out
