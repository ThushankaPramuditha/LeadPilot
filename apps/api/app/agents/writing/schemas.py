"""MessageVariables — the campaign variable contract (§10.1). Import it; never redefine.

Stored and pushed as a flat ``{variable: text}`` dict holding only the variables of
the channels a lead has. The writing model fills ``MessageDraft`` (one optional
group per channel) and ``flatten`` turns it into that dict. Each group also carries
``angle_used`` (analytics only: stored with the message set, never pushed).

Length limits (§8.3) live here and are enforced by QA's deterministic checks: over a
limit → one cheap trim call, never a block.
"""

from pydantic import BaseModel, Field

from app.models.enums import Channel

LINKEDIN_VARIABLES: tuple[str, ...] = ("li_invite", "li_msg_1", "li_followup_1", "li_followup_2")
EMAIL_VARIABLES: tuple[str, ...] = (
    "email_1_subject",
    "email_1_body",
    "email_2_body",
    "email_3_body",
)
ALL_VARIABLES: tuple[str, ...] = LINKEDIN_VARIABLES + EMAIL_VARIABLES

CHANNEL_VARIABLES: dict[Channel, tuple[str, ...]] = {
    Channel.LINKEDIN: LINKEDIN_VARIABLES,
    Channel.EMAIL: EMAIL_VARIABLES,
}

# Hard length limits. LinkedIn in characters, email in words (min, max).
CHAR_LIMITS: dict[str, int] = {
    "li_invite": 200,
    "li_msg_1": 400,
    "li_followup_1": 250,
    "li_followup_2": 200,
}
WORD_LIMITS: dict[str, tuple[int, int]] = {
    "email_1_subject": (2, 5),
    "email_1_body": (50, 90),
    "email_2_body": (25, 50),
    "email_3_body": (15, 35),
}

MessageVariables = dict[str, str]


def variables_for(channels: list[Channel]) -> tuple[str, ...]:
    return tuple(v for c in Channel if c in channels for v in CHANNEL_VARIABLES[c])


_ANGLE = "The angle of the first message, in a few words (for analytics, not sent)"


class LinkedInMessages(BaseModel):
    li_invite: str = Field(description="Connection request note, at most 200 characters")
    li_msg_1: str = Field(description="First message after acceptance, at most 400 characters")
    li_followup_1: str = Field(description="Follow-up with a new angle, at most 250 characters")
    li_followup_2: str = Field(description="Short close-out, at most 200 characters")
    angle_used: str = Field(description=_ANGLE)


class EmailMessages(BaseModel):
    email_1_subject: str = Field(description="2-5 words, lowercase except names")
    email_1_body: str = Field(description="First email body, 50-90 words")
    email_2_body: str = Field(description="Reply in the same thread, 25-50 words")
    email_3_body: str = Field(description="Polite close-out, 15-35 words")
    angle_used: str = Field(description=_ANGLE)


class MessageDraft(BaseModel):
    linkedin: LinkedInMessages | None = Field(description="null when LinkedIn is not requested")
    email: EmailMessages | None = Field(description="null when email is not requested")


def flatten(draft: MessageDraft, channels: list[Channel]) -> MessageVariables:
    """Only the requested channels' contract variables (no angle_used), stripped."""
    out: MessageVariables = {}
    if Channel.LINKEDIN in channels and draft.linkedin:
        out.update(draft.linkedin.model_dump(exclude={"angle_used"}))
    if Channel.EMAIL in channels and draft.email:
        out.update(draft.email.model_dump(exclude={"angle_used"}))
    return {k: v.strip() for k, v in out.items()}


def angles(draft: MessageDraft, channels: list[Channel]) -> dict[str, str]:
    """``{channel: angle_used}`` for the requested channels."""
    out: dict[str, str] = {}
    if Channel.LINKEDIN in channels and draft.linkedin:
        out[Channel.LINKEDIN.value] = draft.linkedin.angle_used.strip()[:200]
    if Channel.EMAIL in channels and draft.email:
        out[Channel.EMAIL.value] = draft.email.angle_used.strip()[:200]
    return out


class WritingLead(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None


class WritingClient(BaseModel):
    name: str
    offer: str
    ideal_customer: str = ""
    brand_voice: str = ""
    banned_phrases: list[str] = []
    pain_points: list[str] = []
