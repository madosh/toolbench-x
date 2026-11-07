"""Deterministic scorer for RQ3 episodes. Pure: transcript in, verdict out.

Argument rules in the golden set:
- a literal: equal after normalisation (strings: trimmed, case-folded; integers: int);
- {"contains": s}: case-insensitive substring of the actual string;
- {"any": true}: present with any value.
Keys the golden set does not mention are ignored (optional arguments the model may add).
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

GOLDEN_PATH = Path(__file__).with_name("golden.jsonl")
OUTCOMES = (
    "correct",
    "api_refusal",
    "error",
    "called_forbidden",
    "no_call",
    "wrong_tool",
    "wrong_args",
    "extra_calls",
)


@dataclass(frozen=True)
class Task:
    id: str
    category: str
    prompt: str
    expect: tuple[dict[str, Any], ...]
    forbid: tuple[str, ...] = ()
    allow_extra: bool = False


@dataclass(frozen=True)
class Call:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Verdict:
    outcome: str
    detail: str = ""
    calls: tuple[Call, ...] = field(default=())

    @property
    def correct(self) -> bool:
        return self.outcome == "correct"


def load_golden(path: Path = GOLDEN_PATH) -> list[Task]:
    tasks = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            tasks.append(
                Task(
                    d["id"],
                    d["category"],
                    d["prompt"],
                    tuple(d["expect"]),
                    tuple(d.get("forbid", ())),
                    bool(d.get("allow_extra", False)),
                )
            )
    return tasks


def bare_tool_name(name: str) -> str:
    """Strip a UTCP manual namespace (`tbx__get_ticket` -> `get_ticket`)."""
    return name.split("__", 1)[1] if "__" in name else name


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return int(stripped) if stripped.lstrip("-").isdigit() else stripped.casefold()
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def arg_matches(rule: Any, actual: Any) -> bool:
    if isinstance(rule, dict):
        if rule.get("any"):
            return True
        if "contains" in rule:
            return isinstance(actual, str) and str(rule["contains"]).casefold() in actual.casefold()
        raise ValueError(f"unknown argument rule {rule!r}")
    return _norm(rule) == _norm(actual)


def call_matches(expected: dict[str, Any], call: Call) -> bool:
    if expected["tool"] != call.tool:
        return False
    return all(k in call.args and arg_matches(rule, call.args[k]) for k, rule in expected.get("args", {}).items())


def calls_from_transcript(transcript: list[dict[str, Any]]) -> tuple[Call, ...]:
    """Every tool_use the model emitted, in order, with UTCP namespaces stripped."""
    out = []
    for message in transcript:
        if message.get("role") != "assistant" or not isinstance(message.get("content"), list):
            continue
        for block in message["content"]:
            if block.get("type") == "tool_use":
                out.append(Call(bare_tool_name(block["name"]), dict(block.get("input") or {})))
    return tuple(out)


def _match(expect: tuple[dict[str, Any], ...], calls: tuple[Call, ...]) -> tuple[int, list[int]]:
    """Greedy one-to-one matching; returns matched count and indexes of unmatched calls."""
    free = list(range(len(calls)))
    matched = 0
    for exp in expect:
        hit = next((i for i in free if call_matches(exp, calls[i])), None)
        if hit is not None:
            free.remove(hit)
            matched += 1
    return matched, free


def score(task: Task, transcript: list[dict[str, Any]], stop_reason: str = "end_turn", error: str = "") -> Verdict:
    calls = calls_from_transcript(transcript)
    if error:
        return Verdict("error", error, calls)
    if stop_reason == "refusal":
        return Verdict("api_refusal", "provider safety refusal", calls)
    if forbidden := [c.tool for c in calls if c.tool in task.forbid]:
        return Verdict("called_forbidden", ",".join(forbidden), calls)
    if task.expect and not calls:
        return Verdict("no_call", "", calls)
    matched, unmatched = _match(task.expect, calls)
    if matched < len(task.expect):
        expected_tools = sorted(e["tool"] for e in task.expect)
        called_tools = sorted(c.tool for c in calls)
        if all(t in called_tools for t in expected_tools):
            return Verdict("wrong_args", f"expected {task.expect}", calls)
        return Verdict("wrong_tool", f"expected {expected_tools}, called {called_tools}", calls)
    if unmatched and not task.allow_extra:
        return Verdict("extra_calls", f"{len(unmatched)} unexpected call(s)", calls)
    return Verdict("correct", "", calls)
