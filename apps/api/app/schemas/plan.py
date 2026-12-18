"""API schemas for plans: the packages clients buy (placeholders for now)."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PlanIn(BaseModel):
    """Create or replace a plan (platform admins)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=40, description="e.g. growth; lowercase, dashes")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    price_usd_month: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    leads_per_month: int = Field(ge=0, le=100_000)
    daily_lead_quota: int = Field(ge=0, le=5000)
    monthly_budget_usd: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    channels: list[str] = Field(min_length=1, max_length=2)
    linkedin_accounts: int = Field(ge=0, le=100)
    inboxes: int = Field(ge=0, le=500)
    seats: int = Field(ge=1, le=1000)
    ai_models: dict[str, str] = Field(default_factory=dict, description="step -> model id")
    active: bool = True
    sort_order: int = Field(default=0, ge=0, le=1000)


class PlanOut(PlanIn):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clients: int = 0  # clients on this plan (admin view)


class PlanAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: UUID | None = Field(description="null: no plan; limits are then set by hand")


class PlanChoice(BaseModel):
    """A client choosing its own plan (no payment step yet: it applies at once)."""

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID


class ClientPlanOut(BaseModel):
    """A client's plan and how much of it is used this month."""

    plan: PlanOut | None
    leads_this_month: int
    spend_this_month: Decimal
    users: int
