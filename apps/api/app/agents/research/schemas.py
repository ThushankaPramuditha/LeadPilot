"""Research agent output, ``ResearchBrief`` (§8.2), and its inputs.

The brief is compact on purpose: it holds only what the writer needs, so every
writing and QA prompt that carries it stays small. The structuring model is told the
limits below; ``agent.compact`` enforces them in code whatever the model wrote.

The brief is produced with strict JSON schema output, so every field is required;
"unknown" is an empty list or an empty string, never an invented value. Briefs stored
before the compact format have extra fields; they are ignored when read.
"""

from typing import Literal

from pydantic import BaseModel, Field

# Size limits (§8.2).
SUMMARY_MAX_WORDS = 40
EVENT_MAX_WORDS = 25
HOOK_MAX_WORDS = 25
PAIN_MAX_WORDS = 15
REASON_MAX_WORDS = 20
SIGNAL_MAX_WORDS = 10
MAX_EVENTS = 3
MAX_HOOKS = 3
MAX_PAINS = 3
MAX_SIGNALS = 3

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
    fact: str = Field(description=f"At most {EVENT_MAX_WORDS} words, from the notes")
    date: str = Field(description="As specific as the source says (YYYY-MM-DD, YYYY-MM) or ''")
    source_url: str = Field(description="URL from the notes that supports this fact")


class PersonalizationHook(BaseModel):
    hook: str = Field(
        description=f"A specific, verifiable detail an opening line could use; "
        f"at most {HOOK_MAX_WORDS} words"
    )
    source_url: str = Field(description="URL from the notes that supports this hook")
    confidence: Confidence


class DoNotContactFlag(BaseModel):
    reason: DoNotContactReason
    evidence: str = Field(description="What in the notes shows this, in one short sentence")
    source_url: str = Field(description="Supporting URL from the notes, or ''")


class ResearchBrief(BaseModel):
    company_summary: str = Field(
        description=f"What the company does and for whom; at most {SUMMARY_MAX_WORDS} words"
    )
    recent_events: list[RecentEvent] = Field(
        description=f"At most {MAX_EVENTS}, last 12 months, most useful first"
    )
    personalization_hooks: list[PersonalizationHook] = Field(
        description=f"At most {MAX_HOOKS}, best first"
    )
    likely_pain_points: list[str] = Field(
        description=f"At most {MAX_PAINS}, each at most {PAIN_MAX_WORDS} words, related to "
        "what the client solves"
    )
    tech_signals: list[str] = Field(
        description="Only tools relevant to the client's offer; usually empty"
    )
    icp_fit_score: int = Field(description="0-100: how well this lead fits the client's ICP")
    icp_fit_reason: str = Field(description=f"At most {REASON_MAX_WORDS} words")
    do_not_contact_flags: list[DoNotContactFlag]


class LeadFacts(BaseModel):
    """What the agent knows about the lead before researching."""

    full_name: str
    title: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    linkedin_url: str | None = None
    location: str | None = None
    icp_score: int | None = None  # rule-based score; below the setting, no person research


class ClientBrief(BaseModel):
    """The client's side of the fit: what they sell and to whom."""

    name: str
    offer: str
    ideal_customer: str
    pain_points: list[str] = []
