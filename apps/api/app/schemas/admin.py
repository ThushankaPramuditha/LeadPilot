"""API schemas for the platform-admin views (ADM-01–03)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ClientHealthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    mode: str
    created_at: datetime
    budget: Decimal | None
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
