"""Benchmark configuration and profiles (defaults = v0.1 scope, METHODOLOGY M3/M4)."""

from dataclasses import dataclass, replace
from typing import Literal

Profile = Literal["local", "netem", "netem-remote", "smoke"]
NetemAt = Literal["backend", "client"]

DEFAULT_ARMS: tuple[str, ...] = ("A0", "A1", "A3", "A4", "A5", "A6")
DEFAULT_PAYLOADS: tuple[str, ...] = ("small", "medium", "large")
DEFAULT_CONCURRENCY: tuple[int, ...] = (1, 8, 32)
DEFAULT_TOKEN_SIZES: tuple[int, ...] = (10, 40)


@dataclass(frozen=True)
class BenchConfig:
    profile: Profile = "local"
    arms: tuple[str, ...] = DEFAULT_ARMS
    payloads: tuple[str, ...] = DEFAULT_PAYLOADS
    concurrency: tuple[int, ...] = DEFAULT_CONCURRENCY
    measured_per_cell: int = 2000  # total across rounds (SPEC D4)
    rounds: int = 10  # the unit of evidence for every interval (SPEC D23)
    warmup: int = 200  # per block, discarded
    seed: int = 20261107
    catalogue_size: int = 10
    token_sizes: tuple[int, ...] = DEFAULT_TOKEN_SIZES
    footprint_repeats: int = 3
    footprint_calls: int = 200
    tls: bool = False  # every lab server serves HTTPS (harness/tls.py)
    capture: bool = True  # one untimed probe call per block, recorded at every lab-owned hop
    tool_latency_ms: float = 0.0  # time the backend spends in each tool call, as a slow real API would
    tool_jitter_ms: float = 0.0  # uniform ± around tool_latency_ms
    remote_tools: str = ""  # a tool side on another machine: path to its manifest (harness/toolside.py)

    @property
    def measured_per_round(self) -> int:
        return -(-self.measured_per_cell // self.rounds)

    @property
    def label(self) -> str:
        """Profile plus the options that change what is measured; used in the run id."""
        out = self.profile + ("-remote-tools" if self.remote_tools else "") + ("-tls" if self.tls else "")
        return out + (f"-tool{self.tool_latency_ms:g}ms" if self.tool_latency_ms else "")

    @property
    def netem(self) -> bool:
        return self.profile in ("netem", "netem-remote")

    @property
    def netem_at(self) -> NetemAt:
        """Where the simulated network sits: in front of the backend, or in front of whatever
        the client talks to first (SPEC §9)."""
        return "client" if self.profile == "netem-remote" else "backend"


def for_profile(profile: Profile) -> BenchConfig:
    if profile == "smoke":
        return replace(
            BenchConfig(profile="smoke"),
            payloads=("small", "large"),
            concurrency=(1, 8),
            measured_per_cell=90,
            rounds=3,
            warmup=10,
            footprint_repeats=1,
            footprint_calls=10,
        )
    return BenchConfig(profile=profile)
