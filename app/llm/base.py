"""Provider-agnostic LLM interface. The LLM only does understanding; it never decides writes."""

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)

# USD per 1M tokens (input, output). Source: Claude API pricing, Dec 2026.
PRICES_USD_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


@dataclass
class Usage:
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def cost_inr(self) -> float:
        pin, pout = PRICES_USD_PER_MTOK.get(self.model, (0.0, 0.0))
        usd = (self.input_tokens * pin + self.output_tokens * pout) / 1_000_000
        return round(usd * get_settings().usd_inr, 6)


class LLMError(Exception):
    pass


class LLMClient(Protocol):
    async def complete_json(
        self, schema: type[T], system: str, messages: list[dict[str, str]]
    ) -> tuple[T, Usage]: ...


def get_llm() -> LLMClient | None:
    """None means: use the rule-based NLU only (works with no API key)."""
    s = get_settings()
    if s.llm_provider == "anthropic" and s.anthropic_api_key:
        from app.llm.anthropic_client import AnthropicLLM

        return AnthropicLLM(api_key=s.anthropic_api_key, model=s.llm_model)
    return None
