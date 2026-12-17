"""Research agent output, ``ResearchBrief`` (§8.2), and its inputs.

The brief is produced with strict JSON schema output, so every field is required;
"unknown" is an empty list or an empty string, never an invented value.
"""

from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]

# Reasons a lead must not be contacted. A closed set, so rejection never rests on
# free text the model made up; anything else goes in the brief, not here.
DoNotContactReason = Literal[
    "left_company",  # no longer works at this company
    "competitor",  # the company competes with the client
    "existing_customer",  # the company already buys from the client
    "sensitive_situation",  # e.g. bankruptcy, mass layoffs, a death: outreach would be harmful
    "not_a_business_contact",  # not a professional in a buying role (student, retired...)
]


class RecentEvent(BaseModel):
    fact: str = Field(description="One sentence, from the research notes")
    date: str = Field(description="As specific as the source says (YYYY-MM-DD, YYYY-MM) or ''")
    source_url: str = Field(description="URL from the notes that supports this fact")


class PersonContext(BaseModel):
    role_focus: str = Field(description="What this person is likely responsible for at work")
    public_activity: list[str] = Field(
        description="Professional public activity only: talks, posts, articles, interviews"
    )


class PersonalizationHook(BaseModel):
    hook: str = Field(description="A specific, verifiable detail an opening line could use")
    source_url: str = Field(description="URL from the notes that supports this hook")
    confidence: Confidence


class DoNotContactFlag(BaseModel):
    reason: DoNotContactReason
    evidence: str = Field(description="What in the notes shows this")
    source_url: str = Field(description="Supporting URL from the notes, or ''")


class ResearchBrief(BaseModel):
    company_summary: str
    what_they_sell: str
    recent_events: list[RecentEvent]
    hiring_signals: list[str]
    tech_signals: list[str]
    person_context: PersonContext
    likely_pain_points: list[str]
    personalization_hooks: list[PersonalizationHook]
    icp_fit_score: int = Field(description="0-100: how well this lead fits the client's ICP")
    icp_fit_reason: str
    do_not_contact_flags: list[DoNotContactFlag]


class LeadFacts(BaseModel):
    """What the agent knows about the lead before researching."""

    full_name: str
    title: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    linkedin_url: str | None = None
    location: str | None = None


class ClientBrief(BaseModel):
    """The client's side of the fit: what they sell and to whom."""

    name: str
    offer: str
    ideal_customer: str
    pain_points: list[str] = []
