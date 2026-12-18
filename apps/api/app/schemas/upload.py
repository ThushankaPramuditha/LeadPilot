"""API schemas for CSV uploads."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RowErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row: int
    error: str


class UploadResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    created: int
    duplicates: int
    invalid: int
    errors: list[RowErrorOut]  # first 100 only


class LeadUploadResult(UploadResult):
    lead_ids: list[UUID]  # leads created, for the progress view
    checks_queued: bool = False  # created leads handed to the worker for checks
