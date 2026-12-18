"""API schemas for onboarding (ONB-02)."""

from pydantic import BaseModel, Field, HttpUrl

from app.agents.onboarding import OnboardingDraft


class DraftRequest(BaseModel):
    website_url: HttpUrl = Field(description="The client's company website")


class SourceOut(BaseModel):
    url: str
    title: str


class DraftResponse(BaseModel):
    draft: OnboardingDraft
    sources: list[SourceOut]
