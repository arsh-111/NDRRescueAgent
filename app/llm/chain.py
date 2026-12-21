"""Zero-cost LLM chain: one OpenAI-compatible client over an ordered list of free-tier providers.

LLM_CHAIN=groq,openrouter,gemini. Each provider is tried in order. A provider is skipped while its circuit is
open (after a 429 / 5xx / timeout) or its per-minute / per-day budget is spent. A call that takes longer than
LLM_TIMEOUT_S (3 s) counts as a failure and falls through to the next provider. When every provider fails, the
caller keeps the rules answer. Gemini goes last: its free tier may use prompts and responses to improve
products, with human review (docs/decisions.md), so only PII-masked text ever reaches any provider (nlu.py
masks before calling).

Nothing about models is assumed at import time. On first use each provider's GET /models is read: a configured
model that the provider no longer lists disables that provider; OpenRouter with no model configured picks the
first ":free" model that supports response_format, and takes the paid-equivalent price from the same model
without ":free". Budgets default to the published free-tier limits (docs/decisions.md, 2026-12-21) and can be
overridden in env; Groq's x-ratelimit-remaining-requests header (requests left today) and OpenRouter's
GET /key free_model_daily_requests refine them at run time.
"""

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.llm.base import LLMError, T, Usage

log = logging.getLogger("app.llm")

# Base URLs from each provider's OpenAI-compatibility docs. Limits and prices: published free-tier limits and
# paid list prices on 2026-12-21 (sources in docs/decisions.md). All overridable: LLM_MODELS / LLM_LIMITS /
# LLM_PRICES, e.g. LLM_LIMITS="groq=10/100,gemini=10/200" (rpm/rpd), LLM_PRICES="groq=0.17/0.36" (USD per 1M).
DEFAULTS: dict[str, dict[str, Any]] = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-20b",
        "rpm": 10,
        "rpd": 100,
        "price": (0.17, 0.36),
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "",  # empty: pick a ":free" model from GET /models at first use
        "rpm": 20,
        "rpd": 50,
        "price": (0.0, 0.0),  # taken from the non-free sibling in GET /models
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash-lite",
        "rpm": 10,  # not stated in the docs (per-project, see AI Studio dashboard): conservative default
        "rpd": 200,
        "price": (0.10, 0.40),
    },
}
CACHE_SIZE = 2048


def _pairs(spec: str) -> dict[str, str]:
    return dict(p.split("=", 1) for p in spec.replace(" ", "").split(",") if "=" in p)


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    rpm: int
    rpd: int
    price_in: float
    price_out: float
    timeout_s: float = 3.0
    open_until: float = 0.0  # circuit breaker: skipped until this monotonic time
    minute: deque[float] = field(default_factory=deque)
    day: deque[float] = field(default_factory=deque)
    ready: bool = False  # model list checked
    disabled: str = ""  # reason, when the provider can't be used at all

    def available(self, now: float) -> bool:
        while self.minute and now - self.minute[0] >= 60:
            self.minute.popleft()
        while self.day and now - self.day[0] >= 86_400:
            self.day.popleft()
        return (
            not self.disabled
            and now >= self.open_until
            and len(self.minute) < self.rpm
            and len(self.day) < self.rpd
        )

    def trip(self, seconds: float, why: str) -> None:
        self.open_until = time.monotonic() + seconds
        log.warning("llm provider=%s circuit open %.0fs: %s", self.name, seconds, why)


class ChainLLM:
    def __init__(self, providers: list[Provider], transport: httpx.AsyncBaseTransport | None = None):
        self.providers = providers
        self._http = httpx.AsyncClient(transport=transport)
        self._cache: OrderedDict[str, tuple[Any, Usage]] = OrderedDict()
        self._lock = asyncio.Lock()

    @classmethod
    def from_settings(cls, s: Settings, transport: httpx.AsyncBaseTransport | None = None) -> "ChainLLM":
        models, limits, prices = _pairs(s.llm_models), _pairs(s.llm_limits), _pairs(s.llm_prices)
        keys = {"groq": s.groq_api_key, "openrouter": s.openrouter_api_key, "gemini": s.gemini_api_key}
        providers = []
        for name in [n.strip() for n in s.llm_chain.split(",") if n.strip()]:
            d = DEFAULTS.get(name)
            if d is None or not keys.get(name):
                log.warning("llm provider=%s skipped: unknown or no API key", name)
                continue
            rpm, rpd = (int(x) for x in limits[name].split("/")) if name in limits else (d["rpm"], d["rpd"])
            pin, pout = (float(x) for x in prices[name].split("/")) if name in prices else d["price"]
            providers.append(
                Provider(
                    name,
                    d["base_url"],
                    keys[name],
                    models.get(name, d["model"]),
                    rpm,
                    rpd,
                    pin,
                    pout,
                    timeout_s=s.llm_timeout_s,
                )  # fmt: skip
            )
        return cls(providers, transport)

    # --- model discovery (no hard-coded model assumptions) -------------------------------------------
    async def _prepare(self, p: Provider) -> None:
        if p.ready:
            return
        p.ready = True
        try:
            r = await self._http.get(f"{p.base_url}/models", headers=self._auth(p), timeout=10)
            r.raise_for_status()
            models = r.json().get("data", [])
        except (httpx.HTTPError, ValueError) as e:
            log.warning("llm provider=%s model list unavailable (%s); using configured model", p.name, e)
            return
        ids = {m.get("id", "").removeprefix("models/") for m in models}
        if p.name == "openrouter" and not p.model:
            free = [m for m in models if m["id"].endswith(":free")
                    and "response_format" in (m.get("supported_parameters") or [])]  # fmt: skip
            if not free:
                p.disabled = "no :free model with response_format"
                return
            p.model = free[0]["id"]
        if p.model not in ids:
            p.disabled = f"model {p.model} not offered any more"
            log.warning("llm provider=%s disabled: %s", p.name, p.disabled)
            return
        if p.name == "openrouter":
            paid = next((m for m in models if m["id"] == p.model.removesuffix(":free")), None)
            if paid and paid.get("pricing"):
                p.price_in = float(paid["pricing"]["prompt"]) * 1e6
                p.price_out = float(paid["pricing"]["completion"]) * 1e6
            await self._refresh_openrouter_day(p)

    async def _refresh_openrouter_day(self, p: Provider) -> None:
        try:
            r = await self._http.get(f"{p.base_url}/key", headers=self._auth(p), timeout=10)
            left = r.json()["data"]["free_model_daily_requests"]["remaining"]
            p.rpd = min(p.rpd, len(p.day) + int(left))
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass

    @staticmethod
    def _auth(p: Provider) -> dict[str, str]:
        return {"Authorization": f"Bearer {p.api_key}"}

    # --- the call -----------------------------------------------------------------------------------
    async def complete_json(
        self, schema: type[T], system: str, messages: list[dict[str, str]]
    ) -> tuple[T, Usage]:
        key = hashlib.sha256(
            json.dumps([schema.__name__, system, messages], ensure_ascii=False).encode()
        ).hexdigest()
        if key in self._cache:
            obj, used = self._cache[key]
            self._cache.move_to_end(key)
            return obj, Usage("cache", used.model, 0, 0)
        sys_prompt = f"{system}\n\nReply with ONLY a JSON object matching this JSON schema:\n" + json.dumps(
            schema.model_json_schema()
        )
        errors = []
        for p in self.providers:
            async with self._lock:
                await self._prepare(p)
                if not p.available(time.monotonic()):
                    errors.append(f"{p.name}: unavailable")
                    continue
            try:
                obj, usage = await self._call(p, schema, sys_prompt, messages)
            except LLMError as e:
                errors.append(f"{p.name}: {e}")
                continue
            self._cache[key] = (obj, usage)
            if len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
            return obj, usage
        raise LLMError("; ".join(errors) or "no providers")

    async def _call(
        self, p: Provider, schema: type[T], system: str, messages: list[dict[str, str]]
    ) -> tuple[T, Usage]:
        convo = [{"role": "system", "content": system}, *messages]
        usage = Usage(p.name, p.model, 0, 0, p.price_in, p.price_out)
        for attempt in range(2):  # first try + one repair retry on the same provider
            now = time.monotonic()
            p.minute.append(now)
            p.day.append(now)
            body = {"model": p.model, "messages": convo, "temperature": 0, "max_tokens": 1024,
                    "response_format": {"type": "json_object"}}  # fmt: skip
            try:
                r = await self._http.post(
                    f"{p.base_url}/chat/completions", json=body, headers=self._auth(p), timeout=p.timeout_s
                )
            except httpx.TimeoutException as e:
                p.trip(30, "timeout")
                raise LLMError(f"timeout after {p.timeout_s}s") from e
            except httpx.HTTPError as e:
                p.trip(30, type(e).__name__)
                raise LLMError(type(e).__name__) from e
            self._read_limits(p, r)
            if r.status_code == 429:
                p.trip(_retry_after(r), "429")
                raise LLMError("429")
            if r.status_code >= 500:
                p.trip(30, str(r.status_code))
                raise LLMError(str(r.status_code))
            if r.status_code >= 400:
                raise LLMError(f"{r.status_code}: {r.text[:200]}")
            data = r.json()
            u = data.get("usage") or {}
            usage.input_tokens += int(u.get("prompt_tokens", 0))
            usage.output_tokens += int(u.get("completion_tokens", 0))
            content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            try:
                return schema.model_validate_json(_strip_fence(content)), usage
            except ValidationError as e:
                if attempt == 1:
                    raise LLMError(f"invalid JSON twice: {e.error_count()} errors") from e
                convo = [*convo, {"role": "assistant", "content": content},
                         {"role": "user", "content": f"Invalid for the schema ({e.errors()[:3]}). "
                          "Reply with the corrected JSON object only."}]  # fmt: skip
        raise AssertionError("unreachable")

    @staticmethod
    def _read_limits(p: Provider, r: httpx.Response) -> None:
        # Groq: x-ratelimit-remaining-requests is requests left TODAY (docs/decisions.md).
        left = r.headers.get("x-ratelimit-remaining-requests")
        if p.name == "groq" and left is not None and left.isdigit():
            p.rpd = min(p.rpd, len(p.day) + int(left))


def _retry_after(r: httpx.Response) -> float:
    try:
        return max(1.0, float(r.headers.get("retry-after", "60")))
    except ValueError:
        return 60.0


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    return t.strip()
