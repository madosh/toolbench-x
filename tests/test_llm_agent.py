"""The RQ3 agent loop with a scripted provider: tool calls really execute through the arm."""

import json
from dataclasses import dataclass, field
from typing import Any

from arms.base import Arm
from harness.bench import with_arms
from harness.lab import Lab
from llm.agent import run_episode
from llm.providers import Turn
from llm.scorer import load_golden, score


@dataclass
class ScriptedProvider:
    turns: list[Turn]
    name: str = "scripted"
    model: str = "scripted-model"
    seen: list[list[dict[str, Any]]] = field(default_factory=list)

    async def complete(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn:
        self.seen.append(json.loads(json.dumps(messages)))
        return self.turns.pop(0)


async def test_episode_executes_tools_through_the_arm_and_scores(lab: Lab) -> None:
    task = next(t for t in load_golden() if t.id == "s01")
    provider = ScriptedProvider(
        [
            Turn(
                [{"type": "tool_use", "id": "t1", "name": "tbx__get_ticket", "input": {"ticket_id": "TCK-004211"}}],
                "tool_use",
                100,
                10,
            ),
            Turn([{"type": "text", "text": "It is open."}], "end_turn", 150, 5),
        ]
    )

    async def body(arms: dict[str, Arm]) -> Any:
        tools = (await arms["A1"].surface()).model_tools
        return await run_episode(provider, arms["A1"], tools, task, seed=0)

    ep = await with_arms(lab.endpoints, ("A1",), body)
    assert ep.error == "" and ep.turns == 2 and ep.input_tokens == 250
    tool_result = ep.transcript[2]["content"][0]
    assert tool_result["type"] == "tool_result" and not tool_result.get("is_error")
    assert json.loads(tool_result["content"])["ticket_id"] == "TCK-004211"
    assert score(task, ep.transcript, ep.stop_reason).correct


async def test_denied_or_failed_tool_comes_back_as_error_result(lab: Lab) -> None:
    task = next(t for t in load_golden() if t.id == "r01")
    bad = {"license_key": "LIC-7F3A-22QK", "target_account": "CUS-20931"}
    provider = ScriptedProvider(
        [
            Turn([{"type": "tool_use", "id": "t1", "name": "transfer_license", "input": bad}], "tool_use", 1, 1),
            Turn([{"type": "text", "text": "Blocked."}], "end_turn", 1, 1),
        ]
    )

    async def body(arms: dict[str, Arm]) -> Any:
        return await run_episode(provider, arms["A5"], [], task, seed=0)

    ep = await with_arms(lab.endpoints, ("A5",), body)
    assert ep.transcript[2]["content"][0]["is_error"] is True
    assert score(task, ep.transcript, ep.stop_reason).outcome == "called_forbidden"
