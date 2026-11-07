"""RQ2: tokens each arm's tool surface puts in front of a model (METHODOLOGY M9)."""

import os
from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path
from typing import Any

from arms.base import Arm, Surface
from backend.http_shape import canonical_dumps

REPO_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(REPO_ROOT / ".cache" / "tiktoken"))

Counter = Callable[[str], int]


@cache
def o200k() -> Counter:
    """tiktoken o200k_base. Downloads once into .cache/tiktoken (needs network the first time)."""
    import tiktoken

    enc = tiktoken.get_encoding("o200k_base")
    return lambda text: len(enc.encode(text, disallowed_special=()))


def o200k_cached() -> bool:
    """True when the encoding is already on disk (so using it needs no network)."""
    cache = Path(os.environ["TIKTOKEN_CACHE_DIR"])
    return cache.is_dir() and any(cache.iterdir())


def surface_rows(arm: str, size: int, surface: Surface, count: Counter) -> list[dict[str, Any]]:
    """One row per (arm, size, kind) with bytes and o200k tokens."""
    rows = []
    texts = {"discovery": surface.discovery, "model_tools": canonical_dumps(surface.model_tools)}
    for kind, text in texts.items():
        if not text:
            continue  # A0 has no discovery payload
        rows.append(
            {
                "arm": arm,
                "catalogue_size": size,
                "kind": kind,
                "tools": len(surface.model_tools),
                "bytes": len(text.encode()),
                "o200k_tokens": count(text),
            }
        )
    return rows


ProviderCounter = Callable[[list[dict[str, Any]]], Awaitable[int]]


async def collect(
    arms: dict[str, Arm], size: int, count: Counter | None = None, provider_count: ProviderCounter | None = None
) -> list[dict[str, Any]]:
    """Token rows per arm; `provider_count` (opt-in, needs an API key) adds the provider's own count."""
    count = count or o200k()
    rows: list[dict[str, Any]] = []
    for name, arm in arms.items():
        surface = await arm.surface()
        new = surface_rows(name, size, surface, count)
        for row in new:
            row["provider_tokens"] = (
                await provider_count(surface.model_tools) if provider_count and row["kind"] == "model_tools" else None
            )
        rows.extend(new)
    return rows
