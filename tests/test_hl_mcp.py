"""A4h: the high-level MCPServer returns the same results, with the same tool contract, as A4."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from arms.base import Arm, Endpoints
from arms.mcp_server_hl import build_server
from arms.registry import make_arm
from backend.catalogue import CATALOGUE_SIZES, catalogue
from harness import conformance
from harness.bench import with_arms
from harness.lab import Lab

# Keys pydantic adds to a generated schema that change nothing about which arguments are accepted.
COSMETIC = {"title"}


def _contract(schema: dict[str, Any]) -> dict[str, Any]:
    """What a schema accepts: per property type/enum/pattern/bounds/default/description, plus required."""
    props = {}
    for name, prop in schema["properties"].items():
        flat = dict(prop)
        if "anyOf" in flat:  # `X | None = None`: the non-null branch carries the constraints
            branch = next(b for b in flat.pop("anyOf") if b.get("type") != "null")
            flat |= branch
            if flat.get("default", "absent") is None:
                del flat["default"]
        props[name] = {k: v for k, v in flat.items() if k not in COSMETIC}
    return {"properties": props, "required": sorted(schema.get("required", []))}


@pytest.mark.parametrize("size", CATALOGUE_SIZES)
def test_a4h_tools_accept_exactly_what_the_catalogue_declares(size: int) -> None:
    tools = {t.name: t for t in asyncio.run(build_server("http://127.0.0.1:1", size).list_tools())}
    assert list(tools) == [s.name for s in catalogue(size)]
    for spec in catalogue(size):
        tool = tools[spec.name]
        assert tool.description == spec.description
        assert _contract(tool.input_schema) == _contract(spec.input_schema), spec.name
        assert tool.output_schema is not None, "a typed return must publish an outputSchema"


async def test_a4h_passes_conformance_and_sends_structured_content(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, hl_mcp=True) as lab:

        async def body(arms: dict[str, Arm]) -> tuple[conformance.ConformanceReport, Any]:
            report = await conformance.check(arms, lambda p: lab.set_controls(payload=p), ("small", "large"))
            raw = await arms["A4h"]._client.call_tool("get_license", {"license_key": "LIC-9QX2-7KDM"})  # type: ignore[attr-defined]
            return report, raw

        report, raw = await with_arms(lab.endpoints, ("A0", "A4", "A4h"), body)
        assert report.ok, report.mismatches
        assert raw.structured_content is not None
        assert raw.content and raw.content[0].type == "text"  # the same result again, as JSON text


async def test_a4h_rejects_arguments_the_schema_forbids(tmp_path: Path) -> None:
    with Lab(tmp_path, size=10, hl_mcp=True) as lab:

        async def body(arms: dict[str, Arm]) -> Any:
            return await arms["A4h"]._client.call_tool("get_license", {"license_key": "not-a-key"})  # type: ignore[attr-defined]

        result = await with_arms(lab.endpoints, ("A0", "A4h"), body)
        assert result.is_error
        assert "should match pattern" in result.content[0].text  # Pydantic refused it before the backend call


def test_a4h_refuses_a_lab_without_the_high_level_server() -> None:
    with pytest.raises(ValueError, match="hl_mcp=True"):
        make_arm("A4h", Endpoints(backend_url="http://127.0.0.1:1"))
