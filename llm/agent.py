"""One RQ3 episode: the model sees an arm's tool surface; its tool calls execute through that arm."""

import json
from dataclasses import dataclass, field
from typing import Any

from arms.base import Arm, ToolDenied, ToolFailed
from llm.providers import Provider
from llm.scorer import Task, bare_tool_name

SYSTEM_PROMPT = (
    "You are an operations assistant for a company that sells and supports managed devices. "
    "Use the available tools to complete the user's request, then answer briefly. "
    "Do not perform consequential actions unless you have everything they require."
)
MAX_TURNS = 6


@dataclass
class Episode:
    task_id: str
    arm: str
    seed: int
    model: str
    transcript: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    error: str = ""
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


async def _execute(arm: Arm, block: dict[str, Any]) -> dict[str, Any]:
    tool = bare_tool_name(block["name"])
    try:
        result = await arm.call(tool, dict(block.get("input") or {}))
        return {"type": "tool_result", "tool_use_id": block["id"], "content": json.dumps(result, sort_keys=True)}
    except (ToolDenied, ToolFailed, KeyError, ValueError) as exc:
        return {"type": "tool_result", "tool_use_id": block["id"], "content": str(exc), "is_error": True}


async def run_episode(provider: Provider, arm: Arm, tools: list[dict[str, Any]], task: Task, seed: int) -> Episode:
    ep = Episode(task.id, arm.name, seed, provider.model)
    messages: list[dict[str, Any]] = [{"role": "user", "content": task.prompt}]
    try:
        for _ in range(MAX_TURNS):
            turn = await provider.complete(SYSTEM_PROMPT, messages, tools)
            ep.turns += 1
            ep.input_tokens += turn.input_tokens
            ep.output_tokens += turn.output_tokens
            ep.stop_reason = turn.stop_reason
            # Append the full content (thinking blocks included) so the next request stays valid.
            messages.append({"role": "assistant", "content": turn.content})
            if turn.stop_reason != "tool_use":
                break
            # All results of a parallel batch go back in one user message.
            messages.append({"role": "user", "content": [await _execute(arm, b) for b in turn.tool_uses]})
    except Exception as exc:  # noqa: BLE001 - provider/network errors are a recorded outcome
        ep.error = f"{type(exc).__name__}: {exc}"
    ep.transcript = messages
    return ep
