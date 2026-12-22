"""API schemas for message sets and the review queue."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.agents.qa.schemas import QAResult
from app.models.enums import LeadStatus


class MessageSetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lead_id: UUID
    version: int
    variables: dict[str, str]
    qa_passed: bool
    qa_result: QAResult | None
    angles: dict[str, str] | None = None  # {channel: angle_used}, analytics only
    created_by: str
    approved_by: str | None
    approved_at: datetime | None
    pushed_linkedin_at: datetime | None = None  # sent on LinkedIn
    pushed_email_at: datetime | None = None  # sent by email
    created_at: datetime


class ReviewLead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    first_name: str | None
    last_name: str | None
    title: str | None
    company_name: str | None
    email: str | None
    linkedin_url: str | None
    icp_score: int | None
    status: LeadStatus


class ReviewItem(BaseModel):
    message_set: MessageSetOut
    lead: ReviewLead


class ReviewPage(BaseModel):
    items: list[ReviewItem]
    total: int
    limit: int
    offset: int


class RejectIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class EditIn(BaseModel):
    variables: dict[str, str] = Field(description="Every variable of the version being edited")
