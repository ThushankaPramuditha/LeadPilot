"""Output schema of the competitor finder."""

from typing import Literal

from pydantic import BaseModel, Field


class CompetitorSuggestion(BaseModel):
    name: str = Field(description="The competitor's company name")
    website: str | None = Field(description="Its website domain, e.g. rival.com; null if unknown")
    linkedin_url: str | None = Field(
        description="Its LinkedIn company page, https://www.linkedin.com/company/<slug>; "
        "null if not found in the research"
    )
    reason: str = Field(description="Why it competes, one short sentence")
    confidence: Literal["high", "medium", "low"] = Field(
        description="high: same offer to the same buyers; medium: strong overlap; low: partial"
    )


class CompetitorList(BaseModel):
    competitors: list[CompetitorSuggestion] = Field(
        description="Direct competitors, best first, at most 8"
    )
