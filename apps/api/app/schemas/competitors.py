"""Competitors found by AI (services.competitors)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CompetitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    domain: str | None
    linkedin_url: str
    reason: str | None
    confidence: str
    followers: int | None
    found_at: datetime


class CompetitorsOut(BaseModel):
    competitors: list[CompetitorOut]
    found_at: datetime | None  # when the AI last looked; null: not yet
    engagers_checked_at: datetime | None  # when their posts were last checked
    refresh_queued: bool = False
