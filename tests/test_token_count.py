"""RQ2 token counting: surfaces are serialised and counted per arm and kind."""

import pytest

from arms.adapters import native_tools
from arms.base import Arm, Surface
from harness import tokens
from harness.bench import with_arms
from harness.lab import Lab


def words(text: str) -> int:
    return len(text.split(","))


def test_surface_rows_count_both_kinds() -> None:
    surface = Surface(discovery='{"tools":[1,2]}', model_tools=[{"name": "a"}, {"name": "b"}])
    rows = tokens.surface_rows("A4", 10, surface, words)
    assert [(r["kind"], r["tools"]) for r in rows] == [("discovery", 2), ("model_tools", 2)]
    assert all(r["o200k_tokens"] > 0 and r["bytes"] > 0 for r in rows)


def test_a0_has_no_discovery_row() -> None:
    rows = tokens.surface_rows("A0", 10, Surface("", native_tools(10)), words)
    assert [r["kind"] for r in rows] == ["model_tools"]


async def test_surfaces_carry_identical_schemas(lab: Lab) -> None:
    """Names aside, every arm shows the model the same descriptions and input schemas."""

    async def body(arms: dict[str, Arm]) -> dict[str, Surface]:
        return {name: await arm.surface() for name, arm in arms.items()}

    surfaces = await with_arms(lab.endpoints, ("A0", "A1", "A4", "A6"), body)
    native = surfaces["A0"].model_tools
    assert surfaces["A4"].model_tools == native
    for utcp in ("A1", "A6"):
        stripped = [{**t, "name": t["name"].removeprefix("tbx__")} for t in surfaces[utcp].model_tools]
        assert stripped == native
    assert surfaces["A1"].discovery and surfaces["A4"].discovery


async def test_provider_counter_is_used_only_for_model_tools(lab: Lab) -> None:
    async def fake_provider(tools: list[dict[str, object]]) -> int:
        return 1000 + len(tools)

    async def body(arms: dict[str, Arm]) -> list[dict[str, object]]:
        return await tokens.collect(arms, 10, words, provider_count=fake_provider)

    rows = await with_arms(lab.endpoints, ("A0", "A4"), body)
    assert {(r["arm"], r["kind"]): r["provider_tokens"] for r in rows} == {
        ("A0", "model_tools"): 1010,
        ("A4", "discovery"): None,
        ("A4", "model_tools"): 1010,
    }


@pytest.mark.skipif(not tokens.o200k_cached(), reason="o200k encoding not cached (run `make install`)")
def test_o200k_counts_a_known_string() -> None:
    count = tokens.o200k()
    assert count("hello world") == 2
    assert count('{"name":"get_ticket"}') > 3
