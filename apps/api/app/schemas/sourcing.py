"""API schemas for running Apollo sourcing by hand (SRC-01)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MAX_MANUAL_LEADS = 100


class SourcingRunIn(BaseModel):
    limit: int = Field(ge=1, le=MAX_MANUAL_LEADS, description="How many new leads to look for")


class SourcingRunOut(BaseModel):
    requested: int  # leads asked of Apollo (0 when skipped)
    created: int  # new leads saved
    duplicates: int  # already stored, skipped
    credits_used: int  # Apollo credits spent on enrichment
    skipped: str | None  # why nothing was requested: profile incomplete, no Apollo, budget...
    error: str | None  # Apollo failed part-way; leads found before it are kept
    checks_queued: bool  # new leads handed to the worker for verify -> score -> research
    lead_ids: list[UUID]  # the new leads, for the progress view


class SalesNavOrderIn(BaseModel):
    search_url: str = Field(
        min_length=10, max_length=4000, description="URL of a Sales Navigator people search"
    )
    limit: int = Field(default=100, ge=25, le=2500, description="How many people at most")


class SalesNavOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    search_url: str
    limit: int
    status: str  # pending | queued … completed | imported | failed | cancelled
    scraped: int
    leads_created: int
    duplicates: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None
