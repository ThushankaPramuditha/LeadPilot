"""Output schema of the onboarding drafter (§8.1, ONB-02)."""

from typing import Literal

from pydantic import BaseModel, Field

# Same levels as services.scoring.SENIORITIES.
Seniority = Literal["c_suite", "vp", "head", "director", "manager", "senior", "entry"]


class OnboardingDraft(BaseModel):
    """A first draft of a client's profile, for a client admin to edit and confirm.

    The first six fields are always drafted (cautiously where the site says little). The
    rest are filled only when the research states them; otherwise null or empty, so the
    form keeps what the person already entered.
    """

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

    company_name: str | None = Field(
        default=None, description="The company's name as written on its site; null if unclear"
    )
    suggested_seniorities: list[Seniority] = Field(
        default_factory=list,
        description="Seniority of the likely buyers, only if the research supports it",
    )
    target_locations: list[str] = Field(
        default_factory=list,
        description="Countries or regions the company serves, only if stated; else empty",
    )
    customer_size_min: int | None = Field(
        default=None, description="Smallest customer size in employees, only if stated"
    )
    customer_size_max: int | None = Field(
        default=None, description="Largest customer size in employees, only if stated"
    )
