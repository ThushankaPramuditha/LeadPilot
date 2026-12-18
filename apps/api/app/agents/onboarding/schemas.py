"""Output schema of the onboarding drafter (§8.1, ONB-02)."""

from pydantic import BaseModel, Field


class OnboardingDraft(BaseModel):
    """A first draft of a client's profile, for a client admin to edit and confirm."""

    offer: str = Field(
        description="What the company sells and the outcome it promises, 1-3 sentences"
    )
    ideal_customer: str = Field(
        description="Who buys it: company type, size, industry, and the buyer's role"
    )
    pain_points: list[str] = Field(description="Problems the offer solves, 3-6 short items")
    brand_voice: str = Field(description="How the company writes: tone, formality, style")
    suggested_titles: list[str] = Field(description="Job titles of likely buyers, 3-8 items")
    suggested_industries: list[str] = Field(description="Industries to target, 2-6 items")
