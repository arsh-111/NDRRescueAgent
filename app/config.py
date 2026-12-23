from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All env vars; documented in .env.example."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./ndr.db"
    eval_hooks_enabled: bool = False

    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = ""
    tms_rate_per_min: float = 27.0
    tms_burst: int = 3
    tms_max_attempts: int = 5
    tms_backoff_base_s: float = 0.5
    tms_backoff_cap_s: float = 8.0
    tms_page_cap: int = 200

    # In-process FakeTMS at /fake-tms; API keys starting with "sk_fake_" are routed to it (tests, demos).
    fake_tms_enabled: bool = False

    # LLM (optional, zero cost): ordered free-tier chain, e.g. "groq,openrouter,gemini"; empty = rules only.
    # Overrides: LLM_MODELS="groq=openai/gpt-oss-20b", LLM_LIMITS="groq=10/100" (rpm/rpd),
    # LLM_PRICES="groq=0.17/0.36" (published USD per 1M in/out, for the paid-equivalent cost only).
    llm_chain: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    gemini_api_key: str = ""
    llm_models: str = ""
    llm_limits: str = ""
    llm_prices: str = ""
    llm_timeout_s: float = 3.0
    usd_inr: float = 88.0

    # Eval path waits at most this long for a write-back before replying.
    writeback_wait_s: float = 20.0

    # NDR ingestion for OUR tenant (TMS_API_KEY). Polling is primary; the webhook is a second trigger.
    poller_enabled: bool = False
    poll_interval_s: float = 60.0
    # Public URL of this app, for webhook registration (Render sets RENDER_EXTERNAL_URL).
    public_base_url: str = ""
    render_external_url: str = ""

    # One reminder after this much silence; still silent after another window -> needs_human.
    reminder_after_minutes: float = 30.0
    reminder_check_s: float = 30.0

    # Contact offered when we close a chat (abuse) or decline a refund/discount ask; brand config overrides.
    ops_contact: str = "help@dellivery.example"
    # phone: STOP silences every shipment to that number for the tenant (legal default).
    # shipment: only this NDR's conversation and AWB (sandbox NDRs all share one phone).
    opt_out_scope: Literal["phone", "shipment"] = "phone"
    console_token: str = ""  # ops console bearer token; empty = console off (it shows PII)
    # false = console open without a token. Only for demo deployments on sandbox data (no real customers).
    console_auth: bool = True

    # Outbound voice call (Twilio) for customers still silent after the reminder. Off unless all are set.
    voice_enabled: bool = False
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""  # E.164, e.g. +14155550100
    # Every call goes to this number instead of the customer's (trial accounts can only call verified numbers,
    # and sandbox NDRs carry fake ones). Leave empty in production.
    voice_test_to: str = ""

    log_level: str = "INFO"

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, v: str) -> str:
        # Render/Heroku give postgres:// or postgresql://; SQLAlchemy async needs the psycopg driver named.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix) :]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()


def public_url() -> str:
    """Where Twilio and the TMS can reach us: PUBLIC_BASE_URL, else the URL Render injects."""
    s = get_settings()
    return (s.public_base_url or s.render_external_url).rstrip("/")
