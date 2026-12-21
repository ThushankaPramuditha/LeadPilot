"""Settings loaded from environment (ARCHITECTURE.md §15)."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    app_env: str = "development"  # development | test | production
    cors_origins: list[str] = ["http://localhost:3000"]
    # Public base URL of this API, used to show clients their webhook URLs.
    public_api_url: str = "http://localhost:8000"
    # The web app's address, for links in alerts.
    web_app_url: str = "http://localhost:3000"

    database_url: str = "postgresql+asyncpg://leadpilot:leadpilot@localhost:5432/leadpilot"
    redis_url: str = "redis://localhost:6379/0"

    openai_api_key: str = ""
    # Pipeline models: no defaults, set them in .env (§7, §15). A call whose model is
    # not set fails with LLMError and the lead waits for a later run.
    model_research: str = ""  # web research (one search call per lead)
    model_structure: str = ""  # research notes -> brief; a cheap model is enough
    model_writing: str = ""  # outreach messages
    model_qa: str = ""  # QA review, sentence fixes and trims; a cheap model is enough
    model_classifier: str = "gpt-5.4-mini"
    model_onboarding: str = "gpt-5.4-mini"

    kms_key_id: str = ""
    encryption_key: str = ""  # local dev only
    # API tokens are minted by the Next.js server (Auth.js session -> short-lived RS256
    # JWT) and verified here with its public key. AUTH_JWKS_URL is the alternative for
    # an external identity provider.
    auth_jwks_url: str = ""
    auth_public_key_path: str = ""
    auth_audience: str = ""
    # Shared secret for the Next.js server's sign-in calls to /internal/auth/*.
    internal_api_key: str = ""

    s3_bucket: str = ""
    s3_endpoint: str = ""
    sentry_dsn: str = ""
    sentry_traces_sample_rate: float = 0.0  # performance tracing off by default
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    email_stagger_days: int = 2
    li_invite_max_chars: int = 280
    research_cache_ttl_days: int = 30
    # web_search tool: how much page content each search pulls in (low | medium | high).
    research_search_context: Literal["low", "medium", "high"] = "low"
    # Leads scoring below this get company research only, no person search.
    person_research_min_score: int = 70
    writer_max_output_tokens: int = 700
    qa_max_output_tokens: int = 300
    # Structuring and writing through the OpenAI Batch API (half price, up to 24 h).
    # Web research stays live: Batch does not run the web_search tool.
    use_openai_batch: bool = False
    # A lead whose AI spend passes this is logged (it is not stopped).
    max_cost_per_lead_usd: Decimal = Decimal("0.05")
    recontact_cooldown_days: int = 90
    classifier_review_threshold: float = 0.6

    # Alert email (CLS-03). Empty SMTP_HOST = email alerts off; Slack is per client.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    push_batch_size: int = 100
    # A sent channel counts as finished this many days after the push (sequence length
    # plus a buffer) when the tool sends no completion event (close_finished_sequences).
    linkedin_sequence_days: int = 30
    email_sequence_days: int = 21
    # Spend share of the monthly budget that triggers the early-warning alert.
    budget_warning_share: float = 0.8

    # Sourcing and validation (milestone 5). Prices turn provider usage into cost_records;
    # set them to your plans' rates (quantities are recorded either way).
    apollo_usd_per_credit: Decimal = Decimal("0")
    verifier_usd_per_check: Decimal = Decimal("0")
    vayne_usd_per_credit: Decimal = Decimal("0")  # e.g. Starter: $49 / 20,000 credits
    # Skip the paid email check when the source itself marked the email verified.
    trust_source_verified_emails: bool = True
    sourcing_max_per_run: int = 500  # cap per client per run, whatever the daily quota
    validation_batch_size: int = 50

    # Dev-only fallbacks; production keys live encrypted in `integrations`.
    dev_apollo_api_key: str = ""
    dev_verifier_api_key: str = ""
    dev_rapidapi_linkedin_host: str = ""
    dev_rapidapi_linkedin_key: str = ""
    dev_heyreach_api_key: str = ""
    dev_instantly_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
