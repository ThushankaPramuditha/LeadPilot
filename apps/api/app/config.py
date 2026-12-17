"""Settings loaded from environment (ARCHITECTURE.md §15)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    app_env: str = "development"  # development | test | production
    cors_origins: list[str] = ["http://localhost:3000"]
    # Public base URL of this API, used to show clients their webhook URLs.
    public_api_url: str = "http://localhost:8000"

    database_url: str = "postgresql+asyncpg://leadpilot:leadpilot@localhost:5432/leadpilot"
    redis_url: str = "redis://localhost:6379/0"

    openai_api_key: str = ""
    model_research: str = "gpt-5.4"
    model_writing: str = "gpt-5.4"
    model_qa: str = "gpt-5.4-mini"
    model_classifier: str = "gpt-5.4-mini"
    model_onboarding: str = "gpt-5.4-mini"

    kms_key_id: str = ""
    encryption_key: str = ""  # local dev only
    auth_jwks_url: str = ""
    auth_audience: str = ""
    # Development only: trust JWTs signed by this local key (see scripts/dev_setup.py).
    auth_dev_public_key_path: str = ""

    s3_bucket: str = ""
    s3_endpoint: str = ""
    sentry_dsn: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    email_stagger_days: int = 2
    li_invite_max_chars: int = 280
    research_cache_ttl_days: int = 7
    recontact_cooldown_days: int = 90
    classifier_review_threshold: float = 0.6
    push_batch_size: int = 100

    # Dev-only fallbacks; production keys live encrypted in `integrations`.
    dev_apollo_api_key: str = ""
    dev_rapidapi_linkedin_host: str = ""
    dev_rapidapi_linkedin_key: str = ""
    dev_heyreach_api_key: str = ""
    dev_instantly_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
