"""Free-tier LLM chain: fall-through, circuit breaker, budgets, cache, model discovery, and PII never sent."""

import json

import httpx
import pytest

from app.agent.nlu import LlmNlu, understand
from app.agent.validators import IST
from app.config import Settings
from app.llm.base import LLMError
from app.llm.chain import ChainLLM

OK = {
    k: False
    for k in ("affirm", "deny", "decline", "prepaid", "promise_ask", "abuse", "off_topic", "wants_human")
}
OK |= {"day_offset": 1, "slot": "evening", "line1": None, "landmark": None, "pincode": None}
MODELS = {
    "groq": [{"id": "openai/gpt-oss-20b"}],
    "openrouter": [
        {
            "id": "acme/tiny:free",
            "supported_parameters": ["response_format"],
            "pricing": {"prompt": "0", "completion": "0"},
        },
        {"id": "acme/tiny", "pricing": {"prompt": "0.0000002", "completion": "0.0000004"}},
    ],
    "gemini": [{"id": "models/gemini-2.5-flash-lite"}],
}
HOSTS = {"api.groq.com": "groq", "openrouter.ai": "openrouter", "generativelanguage.googleapis.com": "gemini"}


class Fake:
    """Scripted OpenAI-compatible providers. behaviour[name] = list of 'ok' | 'bad_json' | 429 | 500 | 'timeout'."""

    def __init__(self, **behaviour):
        self.behaviour = {k: list(v) for k, v in behaviour.items()}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        name = HOSTS[req.url.host]
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": MODELS[name]})
        if req.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"free_model_daily_requests": {"remaining": 50}}})
        body = json.loads(req.content)
        self.calls.append((name, body))
        step = (self.behaviour.get(name) or ["ok"]).pop(0) if self.behaviour.get(name) else "ok"
        if step == "timeout":
            raise httpx.ReadTimeout("slow", request=req)
        if isinstance(step, int):
            return httpx.Response(step, headers={"retry-after": "5"}, json={"error": "x"})
        content = "not json" if step == "bad_json" else "```json\n" + json.dumps(OK) + "\n```"
        return httpx.Response(
            200,
            headers={"x-ratelimit-remaining-requests": "99"},
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 400, "completion_tokens": 60},
            },
        )


def chain(fake: Fake, names="groq,openrouter,gemini", **kw) -> ChainLLM:
    s = Settings(llm_chain=names, groq_api_key="g", openrouter_api_key="o", gemini_api_key="m", **kw)
    return ChainLLM.from_settings(s, transport=httpx.MockTransport(fake))


MSG = [{"role": "user", "content": "kal shaam"}]


async def test_first_provider_answers_with_usage_and_paid_equivalent():
    fake = Fake()
    out, usage = await chain(fake).complete_json(LlmNlu, "sys", MSG)
    assert out.slot == "evening" and usage.provider == "groq" and usage.cost_inr == 0.0
    assert usage.paid_equiv_inr == pytest.approx((400 * 0.17 + 60 * 0.36) / 1e6 * 88, abs=1e-5)
    body = fake.calls[0][1]
    assert body["response_format"] == {"type": "json_object"} and body["model"] == "openai/gpt-oss-20b"


@pytest.mark.parametrize("failure", [429, 500, "timeout"])
async def test_failure_falls_through_and_opens_the_circuit(failure):
    fake = Fake(groq=[failure])
    c = chain(fake)
    _, usage = await c.complete_json(LlmNlu, "sys", MSG)
    assert usage.provider == "openrouter"
    _, usage = await c.complete_json(LlmNlu, "sys", [{"role": "user", "content": "other"}])
    assert usage.provider == "openrouter"  # groq still tripped
    assert [n for n, _ in fake.calls] == ["groq", "openrouter", "openrouter"]


async def test_openrouter_picks_a_free_model_and_prices_it_from_the_paid_sibling():
    fake = Fake()
    _, usage = await chain(fake, names="openrouter").complete_json(LlmNlu, "sys", MSG)
    assert usage.model == "acme/tiny:free" and usage.price_in == pytest.approx(0.2)


async def test_unlisted_model_disables_provider():
    fake = Fake()
    c = chain(fake, names="groq,gemini", llm_models="groq=retired/model")
    _, usage = await c.complete_json(LlmNlu, "sys", MSG)
    assert usage.provider == "gemini" and "not offered" in c.providers[0].disabled


async def test_per_minute_budget_then_fall_through():
    fake = Fake()
    c = chain(fake, names="groq,gemini", llm_limits="groq=2/100")
    used = [
        (await c.complete_json(LlmNlu, "sys", [{"role": "user", "content": str(i)}]))[1].provider
        for i in range(3)
    ]
    assert used == ["groq", "groq", "gemini"]


async def test_one_repair_retry_then_next_provider():
    fake = Fake(groq=["bad_json", "bad_json"], openrouter=["bad_json", "ok"])
    _, usage = await chain(fake).complete_json(LlmNlu, "sys", MSG)
    assert usage.provider == "openrouter"
    assert [n for n, _ in fake.calls] == ["groq", "groq", "openrouter", "openrouter"]


async def test_all_fail_raises_and_cache_serves_repeats():
    fake = Fake(groq=[500], openrouter=[429], gemini=["timeout"])
    with pytest.raises(LLMError):
        await chain(fake).complete_json(LlmNlu, "sys", MSG)
    fake = Fake()
    c = chain(fake)
    await c.complete_json(LlmNlu, "sys", MSG)
    _, usage = await c.complete_json(LlmNlu, "sys", MSG)
    assert usage.provider == "cache" and len(fake.calls) == 1


async def test_no_raw_pii_reaches_any_provider():
    """Every provider fails over to the next, so the same masked prompt is sent to all three."""
    from datetime import datetime

    fake = Fake(groq=[500], openrouter=[429])
    text = "Kavya Sharma here, call +91 98765 43210 or kavya.s@mail.com. Not 108, Civil Lines, deliver kal"
    n, usage = await understand(
        text, chain(fake), expect_address=False, known_name="Kavya Sharma", known_address="108, Civil Lines",
        missing=["date", "slot"], now=datetime(2026, 12, 21, 10, tzinfo=IST),
    )  # fmt: skip
    assert usage and usage.provider == "gemini" and n.slot == "evening"
    assert {name for name, _ in fake.calls} == {"groq", "openrouter", "gemini"}
    for _, body in fake.calls:
        sent = json.dumps(body, ensure_ascii=False)
        for raw in (
            "Kavya",
            "Sharma",
            "98765",
            "43210",
            "kavya.s@mail.com",
            "108, Civil Lines",
            "Civil Lines",
        ):
            assert raw not in sent, raw
