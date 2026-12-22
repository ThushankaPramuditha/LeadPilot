"""API schemas for the platform-admin views (ADM-01–03)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import IntegrationProvider, IntegrationStatus
from app.schemas.campaign_mapping import CampaignMappingsOut


class ClientHealthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    mode: str
    created_at: datetime
    budget: Decimal | None
    plan: str | None
    plan_id: UUID | None = None
    spend_month: Decimal
    leads: dict[str, int]
    integrations: dict[str, str]
    pushes_given_up: int
    pushes_retrying: int
    webhook_events_failed: int  # closed with an error in the last 30 days
    webhook_events_pending: int
    last_webhook_at: datetime | None
    replies_to_review: int
    replies_unclassified: int
    problems: list[str]


class ClientCostsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    client_id: UUID
    name: str
    by_kind: dict[str, Decimal]
    total: Decimal


class CostsOut(BaseModel):
    month: str
    clients: list[ClientCostsOut]
    total: Decimal


class PlatformKeyOut(BaseModel):
    """A platform key's state. The key itself is never returned."""

    provider: IntegrationProvider
    status: IntegrationStatus | None  # None: not set yet
    updated_at: datetime | None
    has_webhook_secret: bool
    sends_webhooks: bool


class PlatformKeySaved(PlatformKeyOut):
    webhook_secret: str | None = Field(
        description="Shown once, when first created. Store it in the provider's webhook "
        "settings for every client's webhook URL."
    )


class WebhookSecretOut(BaseModel):
    webhook_secret: str = Field(description="Shown once; the previous secret stops working")


class ClientKeyOut(BaseModel):
    provider: IntegrationProvider
    owner: Literal["client", "platform"] | None  # None: no key anywhere
    status: IntegrationStatus | None


class ClientKeySaved(ClientKeyOut):
    """A client's own key, saved by a platform admin."""

    webhook_secret: str | None = Field(
        description="Shown once, when first created: this client's webhook secret for its "
        "own workspace (HeyReach: ?token= on the URL; Instantly: X-Webhook-Secret header)"
    )
    webhook_url: str | None = None
    campaign_cleared: bool = Field(
        description="The channel's campaign was in the other workspace and was removed; "
        "choose one from the new workspace"
    )


class ClientKeyRemoved(BaseModel):
    campaign_cleared: bool


class ClientSendingOut(BaseModel):
    """What a platform admin needs to set up one client's sending."""

    client_id: UUID
    name: str
    keys: list[ClientKeyOut]
    webhook_urls: dict[str, str]  # provider -> the URL to give that provider for this client
    mappings: CampaignMappingsOut
