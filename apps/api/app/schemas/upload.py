"""API schemas for CSV uploads."""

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
