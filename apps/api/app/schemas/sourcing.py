"""API schemas for running Apollo sourcing by hand (SRC-01)."""

from uuid import UUID

from pydantic import BaseModel, Field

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
