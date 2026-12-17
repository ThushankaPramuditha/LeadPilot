"""API schemas for replies and their classification (§8.5, §10.6)."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.agents.classifier import ReplyLabel
from app.models.enums import Channel
from app.schemas.review import ReviewLead


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lead_id: UUID
    channel: Channel
    text: str
    subject: str | None
    received_at: datetime
    classification: str | None
    confidence: float | None
    summary: str | None
    follow_up_date: date | None
    referral: dict[str, Any] | None
    classified_at: datetime | None
    classified_by: str | None
    needs_review: bool
    alerted_at: datetime | None


class ReplyItem(BaseModel):
    reply: ReplyOut
    lead: ReviewLead


class ReplyPage(BaseModel):
    items: list[ReplyItem]
    total: int
    limit: int
    offset: int


class ReferralIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    title: str | None = Field(default=None, max_length=200)


class ClassifyIn(BaseModel):
    label: ReplyLabel
    follow_up_date: date | None = None
    referral: ReferralIn | None = None
    summary: str = Field(default="", max_length=500)
