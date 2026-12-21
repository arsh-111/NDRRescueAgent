"""Provider-agnostic LLM interface. The LLM only does understanding; it never decides writes."""

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


@dataclass
class Usage:
    provider: str  # "groq" | "openrouter" | "gemini" | "cache"
    model: str
    input_tokens: int
    output_tokens: int
    price_in: float = 0.0  # USD per 1M tokens at the provider's PUBLISHED paid price (paid-equivalent)
    price_out: float = 0.0
    free: bool = True  # free tier: what we actually pay is 0

    @property
    def paid_equiv_inr(self) -> float:
        usd = (self.input_tokens * self.price_in + self.output_tokens * self.price_out) / 1_000_000
        return round(usd * get_settings().usd_inr, 6)

    @property
    def cost_inr(self) -> float:
        return 0.0 if self.free else self.paid_equiv_inr


class LLMError(Exception):
    pass


class LLMClient(Protocol):
    async def complete_json(
        self, schema: type[T], system: str, messages: list[dict[str, str]]
    ) -> tuple[T, Usage]: ...


def get_llm() -> LLMClient | None:
    """None means: use the rule-based NLU only (works with no API key)."""
    from app.llm.chain import ChainLLM

    chain = ChainLLM.from_settings(get_settings())
    return chain if chain.providers else None
