"""Backend determinism, payload sizing, generator plausibility, HTTP mapping, UTCP manual validity."""

import re

import pytest
from utcp.data.utcp_manual import UtcpManualSerializer

from backend.catalogue import CORE_TOOLS, catalogue
from backend.generator import generate_tools
from backend.http_shape import build_request, match_route
from backend.payloads import PAYLOAD_TARGET_BYTES, render
from backend.utcp_manual import build_manual
from harness.conformance import PROBES


@pytest.mark.parametrize("payload", list(PAYLOAD_TARGET_BYTES))
def test_render_is_deterministic_and_sized(payload: str) -> None:
    specs = {s.name: s for s in CORE_TOOLS}
    target = PAYLOAD_TARGET_BYTES[payload]
    for tool, args in PROBES:
        body = render(specs[tool], args, payload)  # type: ignore[arg-type]
        assert body == render(specs[tool], dict(args), payload)  # type: ignore[arg-type]
        assert target <= len(body) <= target * 1.25 + 150


def test_generator_is_deterministic_plausible_and_large_enough() -> None:
    big = catalogue(150)
    assert len(big) == 150
    assert len({t.name for t in big}) == 150

    def fingerprint(n: int) -> list[tuple[str, str, str]]:
        return [(t.name, t.description, str(t.input_schema)) for t in generate_tools(n)]

    assert fingerprint(20) == fingerprint(20)
    for t in big:
        assert re.fullmatch(r"[a-z]+(_[a-z]+)+", t.name), t.name
        assert not re.search(r"tool_?\d", t.name)
        assert len(t.description) > 30


def test_every_tool_round_trips_through_the_http_mapping() -> None:
    for spec in catalogue(150):
        args = {p: "X-1" for p in spec.path_params} | {"query": "a b"}
        req = build_request(spec, args)
        matched = match_route(spec.method, req.path, 150)
        assert matched is not None and matched[0] is spec


def test_utcp_manual_validates_with_the_utcp_library() -> None:
    manual = UtcpManualSerializer().validate_dict(build_manual("http://127.0.0.1:9/", 40))
    assert len(manual.tools) == 40
    assert manual.tools[0].tool_call_template.url.startswith("http://127.0.0.1:9/")  # type: ignore[attr-defined]


def test_catalogue_uses_no_boolean_arguments() -> None:
    """aiohttp (UTCP) rejects bool query values; the catalogue must not need them."""
    for spec in catalogue(150):
        assert all(p.get("type") != "boolean" for p in spec.input_schema["properties"].values())
