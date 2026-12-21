"""Claude adapter: structured outputs via messages.parse, one repair retry, usage reported for ₹ costing."""

import anthropic
from pydantic import ValidationError

from app.llm.base import LLMError, T, Usage


class AnthropicLLM:
    def __init__(self, api_key: str, model: str):
        self.model = model
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=15.0, max_retries=2)

    async def complete_json(
        self, schema: type[T], system: str, messages: list[dict[str, str]]
    ) -> tuple[T, Usage]:
        total = Usage(self.model, 0, 0)
        for _ in range(2):  # first try + one repair retry
            try:
                resp = await self.client.messages.parse(
                    model=self.model,
                    max_tokens=2048,
                    system=system,
                    messages=messages,  # type: ignore[arg-type]
                    output_format=schema,
                    output_config={"effort": "low"},
                )
            except (anthropic.APIError, ValidationError) as e:
                last: Exception = e
                continue
            total.input_tokens += resp.usage.input_tokens
            total.output_tokens += resp.usage.output_tokens
            if resp.stop_reason == "refusal" or resp.parsed_output is None:
                last = LLMError(f"no parsed output (stop_reason={resp.stop_reason})")
                continue
            return resp.parsed_output, total
        raise LLMError(str(last)) from last
