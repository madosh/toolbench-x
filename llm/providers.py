"""Provider-agnostic model interface (RQ3).

Messages use the Anthropic content-block shape as the internal lingua franca; a provider for
another vendor translates at its edge. The SDK import is lazy so `import llm` stays light.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

# $ per million tokens (input, output) — Claude API list prices, cached 2026-10-06.
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"  # Opus 5.5's own default, set explicitly so it is recorded


@dataclass(frozen=True)
class Turn:
    """One model response: its content blocks (as plain dicts), stop reason and usage."""

    content: list[dict[str, Any]]
    stop_reason: str
    input_tokens: int
    output_tokens: int

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]


class Provider(Protocol):
    name: str
    model: str

    async def complete(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn: ...


@dataclass
class AnthropicProvider:
    """Claude via the official SDK. No sampling params (rejected by current models); thinking
    stays at the model default; no server-side fallback, so a refusal is scored, not rerouted."""

    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    max_tokens: int = 16000
    name: str = "anthropic"
    _client: Any = field(default=None, repr=False)

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic()
        return self._client

    async def complete(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn:
        resp = await self._sdk().messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=messages,
            tools=tools,
            tool_choice={"type": "auto"},
            output_config={"effort": self.effort},
        )
        return Turn(
            content=[b.model_dump(mode="json", exclude_none=True) for b in resp.content],
            stop_reason=resp.stop_reason or "unknown",
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
        )

    async def count_tool_tokens(self, tools: list[dict[str, Any]]) -> int:
        """Provider-tokenizer cost of a tool list: count(with tools) - count(without)."""
        probe = [{"role": "user", "content": "Hello"}]
        sdk = self._sdk()
        with_tools = await sdk.messages.count_tokens(model=self.model, messages=probe, tools=tools)
        without = await sdk.messages.count_tokens(model=self.model, messages=probe)
        return int(with_tools.input_tokens - without.input_tokens)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1e6
