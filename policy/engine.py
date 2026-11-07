"""The policy decision function shared by the gateway (A5) and the sidecar (A6). Pure."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_POLICY = Path(__file__).with_name("policy.yaml")


@dataclass(frozen=True)
class Constraint:
    required: bool = False
    enum: tuple[Any, ...] | None = None
    max: int | None = None
    pattern: str | None = None


@dataclass(frozen=True)
class Policy:
    tools: dict[str, dict[str, Constraint]]


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule: str  # "allow" | "not_allowlisted" | "constraint:<arg>:<kind>"


def parse_policy(doc: dict[str, Any]) -> Policy:
    if doc.get("default") != "deny":
        raise ValueError("policy must be default-deny")
    tools: dict[str, dict[str, Constraint]] = {}
    for tool, args in (doc.get("tools") or {}).items():
        tools[tool] = {
            arg: Constraint(
                required=bool(c.get("required", False)),
                enum=tuple(c["enum"]) if "enum" in c else None,
                max=c.get("max"),
                pattern=c.get("pattern"),
            )
            for arg, c in (args or {}).items()
        }
    return Policy(tools=tools)


def load_policy(path: Path = DEFAULT_POLICY) -> Policy:
    return parse_policy(yaml.safe_load(path.read_text(encoding="utf-8")))


def _violation(value: Any, c: Constraint) -> str | None:
    if c.enum is not None and value not in c.enum:
        return "enum"
    if c.max is not None and (not isinstance(value, int) or value > c.max):
        return "max"
    if c.pattern is not None and (not isinstance(value, str) or not re.fullmatch(c.pattern, value)):
        return "pattern"
    return None


def decide(policy: Policy, tool: str, args: dict[str, Any]) -> Decision:
    """Allow only allowlisted tools whose arguments satisfy every constraint."""
    constraints = policy.tools.get(tool)
    if constraints is None:
        return Decision(False, "not_allowlisted")
    for arg, c in sorted(constraints.items()):
        if arg not in args:
            if c.required:
                return Decision(False, f"constraint:{arg}:required")
            continue
        if kind := _violation(args[arg], c):
            return Decision(False, f"constraint:{arg}:{kind}")
    return Decision(True, "allow")
