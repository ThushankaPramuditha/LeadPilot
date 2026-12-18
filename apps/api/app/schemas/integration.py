"""API schemas for integrations. API keys are accepted, never returned (SEC-02)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.enums import IntegrationProvider, IntegrationStatus


class IntegrationSave(BaseModel):
    api_key: str = Field(min_length=8, max_length=1000)

    @field_validator("api_key")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value or any(c.isspace() for c in value):
            raise ValueError("API key must not contain spaces")
        return value


class IntegrationOut(BaseModel):
    provider: IntegrationProvider
    owner: Literal["client", "platform"] = Field(
        description="client: the client's own key; platform: managed by LeadPilot"
    )
    status: IntegrationStatus
    updated_at: datetime | None
    webhook_url: str | None = Field(description="Paste into the provider's webhook settings")
    has_webhook_secret: bool


class IntegrationSaved(IntegrationOut):
    webhook_secret: str | None = Field(
        description="Shown once, when first created. Store it in the provider's webhook settings."
    )


class CampaignOut(BaseModel):
    id: str
    name: str
    status: str | None
    account_ids: list[str]
