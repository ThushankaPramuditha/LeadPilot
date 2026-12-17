"""API schemas for the client profile."""

from pydantic import BaseModel, Field, model_validator


class IcpProfile(BaseModel):
    """Ideal customer profile, stored in ``clients.icp``. Empty list = no constraint."""

    titles: list[str] = Field(default_factory=list, description="Keywords matched in job title")
    seniorities: list[str] = Field(default_factory=list)  # see services.scoring.SENIORITIES
    industries: list[str] = Field(default_factory=list)
    company_size_min: int | None = Field(default=None, ge=1)
    company_size_max: int | None = Field(default=None, ge=1)
    locations: list[str] = Field(default_factory=list, description="Matched as substrings")

    @model_validator(mode="after")
    def _size_range(self) -> "IcpProfile":
        lo, hi = self.company_size_min, self.company_size_max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("company_size_min must be <= company_size_max")
        return self
