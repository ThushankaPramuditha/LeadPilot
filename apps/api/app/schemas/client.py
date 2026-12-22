"""API schemas for the client profile, mode and setup status (ONB-01, ONB-03-07)."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import ClientMode, IntegrationProvider, IntegrationStatus


class HiringSignal(BaseModel):
    """Only companies hiring now for these roles: a sign they need help with that work."""

    job_titles: list[str] = Field(
        min_length=1, max_length=20, description="Roles in the company's open job posts"
    )
    posted_within_days: int = Field(default=30, ge=1, le=90)
    min_open_jobs: int = Field(default=1, ge=1, le=100, description="Open jobs, any role")


class HiringLeads(BaseModel):
    """Find leads at companies hiring for these roles: a lead source of its own (it does
    not narrow the other searches, unlike ``HiringSignal``)."""

    job_titles: list[str] = Field(
        min_length=1, max_length=20, description="Roles in the company's open job posts"
    )
    posted_within_days: int = Field(default=30, ge=1, le=90)


class FundingSignal(BaseModel):
    """Only companies that raised money recently: budget to spend, pressure to grow."""

    within_days: int = Field(default=180, ge=30, le=730)
    min_amount_usd: int | None = Field(default=None, ge=0, description="Latest round, USD")


class TechSignal(BaseModel):
    """Companies by the tools they use: a tool you work with, or one you replace."""

    uses_any: list[str] = Field(default_factory=list, max_length=20, description="Tool names")
    not_using: list[str] = Field(default_factory=list, max_length=20, description="Tool names")

    @model_validator(mode="after")
    def _some_tool(self) -> "TechSignal":
        if not any(t.strip() for t in [*self.uses_any, *self.not_using]):
            raise ValueError("name at least one tool")
        return self


class IcpProfile(BaseModel):
    """Ideal customer profile, stored in ``clients.icp``. Empty list = no constraint.

    ``description`` and ``pain_points`` guide research and writing; scoring uses the
    structured fields only (``services.scoring``).
    """

    description: str = Field(default="", max_length=2000, description="Who the ideal buyer is")
    pain_points: list[str] = Field(default_factory=list, max_length=20)
    titles: list[str] = Field(
        default_factory=list, max_length=50, description="Keywords matched in job title"
    )
    seniorities: list[str] = Field(default_factory=list)  # see services.scoring.SENIORITIES
    industries: list[str] = Field(default_factory=list, max_length=50)
    company_size_min: int | None = Field(default=None, ge=1)
    company_size_max: int | None = Field(default=None, ge=1)
    locations: list[str] = Field(
        default_factory=list, max_length=50, description="Matched as substrings"
    )
    hiring: HiringSignal | None = None
    hiring_leads: HiringLeads | None = None
    funding: FundingSignal | None = None
    tech: TechSignal | None = None

    @model_validator(mode="after")
    def _size_range(self) -> "IcpProfile":
        lo, hi = self.company_size_min, self.company_size_max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("company_size_min must be <= company_size_max")
        return self


class ClientProfileUpdate(BaseModel):
    """PUT /client/profile: the whole editable profile."""

    name: str = Field(min_length=1, max_length=200)
    offer: str = Field(default="", max_length=5000)
    website: str = Field(default="", max_length=255, description="The company's website")
    icp: IcpProfile = Field(default_factory=IcpProfile)
    brand_voice: str = Field(default="", max_length=2000)
    banned_phrases: list[str] = Field(default_factory=list, max_length=200)
    score_threshold: int = Field(default=60, ge=0, le=100)
    monthly_budget_usd: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    daily_lead_quota: int = Field(
        default=0, ge=0, le=5000, description="New leads to source per day; 0 turns sourcing off"
    )


class ModeUpdate(BaseModel):
    mode: ClientMode


class SetupStatus(BaseModel):
    """What is still missing before leads can flow (shown on the onboarding page)."""

    profile_complete: bool
    integrations: dict[IntegrationProvider, IntegrationStatus]
    linkedin_mapped: bool
    email_mapped: bool
    start_blockers: list[str] = []  # what must be done before Start (empty: ready)


class ClientProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    mode: ClientMode
    offer: str | None
    website: str | None = None
    icp: IcpProfile
    brand_voice: str | None
    banned_phrases: list[str]
    score_threshold: int
    monthly_budget_usd: Decimal | None
    daily_lead_quota: int
    plan_id: uuid.UUID | None = None  # on a plan, quota, budget and AI models are the plan's
    started_at: datetime | None = None  # null: not started (or paused); no new leads


class ClientOverview(BaseModel):
    profile: ClientProfileOut
    setup: SetupStatus
