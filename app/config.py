from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All env vars; documented in .env.example."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./ndr.db"
    eval_hooks_enabled: bool = False

    tms_base_url: str = "https://d1koyi9gmfyw6w.cloudfront.net"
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

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
