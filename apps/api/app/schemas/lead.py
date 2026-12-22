"""API schemas for leads."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.agents.research.schemas import ResearchBrief
from app.models.enums import EmailStatus, LeadSourceKind, LeadStatus
from app.schemas.review import MessageSetOut


class LeadSignal(BaseModel):
    """Why a lead was picked now. Shown to the client and given to the writer as a fact."""

    kind: Literal["hiring", "funding", "tech", "new_role", "post", "visit", "news", "engaged"]
    text: str  # e.g. "Hiring: Sales Development Representative"
    date: str | None = None  # YYYY-MM-DD, when the source dates it
    url: str | None = None


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    first_name: str | None
    last_name: str | None
    title: str | None
    company_name: str | None
    company_domain: str | None
    email: str | None
    email_status: EmailStatus
    linkedin_url: str | None
    source: LeadSourceKind
    icp_score: int | None
    status: LeadStatus
    status_reason: str | None
    signals: list[LeadSignal] | None = None
    created_at: datetime
    updated_at: datetime


class LeadPage(BaseModel):
    items: list[LeadOut]
    total: int
    limit: int
    offset: int


class LeadHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: LeadStatus | None
    to_status: LeadStatus
    reason: str | None
    actor: str
    created_at: datetime


class SourceOut(BaseModel):
    url: str
    title: str


class ResearchOut(BaseModel):
    brief: ResearchBrief
    sources: list[SourceOut]
    created_at: datetime


class LeadDetail(LeadOut):
    seniority: str | None
    industry: str | None
    company_size: int | None
    location: str | None
    source_ref: str | None
    rejected_reason: str | None
    last_contacted_at: datetime | None
    history: list[LeadHistoryOut]
    research: ResearchOut | None = None
    messages: list[MessageSetOut] = []  # newest version first
    cost_usd: Decimal = Decimal(0)  # everything spent on this lead (AI, data, checks)


Stage = Literal["checking", "researching", "writing", "review", "approved", "sent", "rejected"]


class ProgressIn(BaseModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=1000)


class LeadProgressOut(BaseModel):
    id: UUID
    first_name: str | None
    last_name: str | None
    title: str | None
    company_name: str | None
    status: LeadStatus
    stage: Stage
    reason: str | None  # why it was rejected, when it was


class ProgressOut(BaseModel):
    total: int  # of the ids given, those that are this client's leads
    stages: dict[Stage, int]
    leads: list[LeadProgressOut]  # first 100, in the order given
