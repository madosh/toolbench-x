"""Shared fixtures. Everything runs on localhost; no API keys, no outbound network."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from harness.lab import Lab


@pytest.fixture(scope="session")
def lab(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Lab]:
    """One lab (backend, MCP HTTP server, gateway, sidecar) for the whole test session."""
    with Lab(Path(tmp_path_factory.mktemp("lab")), size=10) as running:
        yield running
