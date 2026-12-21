from functools import lru_cache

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

    # LLM (optional): "none" = rule-based NLU only.
    llm_provider: str = "none"
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"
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
