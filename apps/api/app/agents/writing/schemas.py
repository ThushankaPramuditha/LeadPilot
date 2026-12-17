"""MessageVariables — the campaign variable contract (§10.1). Import it; never redefine.

Stored and pushed as a flat ``{variable: text}`` dict holding only the variables of
the channels a lead has. The writing model fills ``MessageDraft`` (one optional
group per channel) and ``flatten`` turns it into that dict.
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

MessageVariables = dict[str, str]


def variables_for(channels: list[Channel]) -> tuple[str, ...]:
    return tuple(v for c in Channel if c in channels for v in CHANNEL_VARIABLES[c])


class LinkedInMessages(BaseModel):
    li_invite: str = Field(description="Connection request note")
    li_msg_1: str = Field(description="First message after the connection is accepted")
    li_followup_1: str = Field(description="Follow-up if there is no reply")
    li_followup_2: str = Field(description="Last, short follow-up")


class EmailMessages(BaseModel):
    email_1_subject: str = Field(description="Subject line of the first email")
    email_1_body: str = Field(description="First email body")
    email_2_body: str = Field(description="Follow-up in the same thread")
    email_3_body: str = Field(description="Short close-out email")


class MessageDraft(BaseModel):
    linkedin: LinkedInMessages | None = Field(description="null when LinkedIn is not requested")
    email: EmailMessages | None = Field(description="null when email is not requested")


def flatten(draft: MessageDraft, channels: list[Channel]) -> MessageVariables:
    """Only the requested channels' variables, stripped."""
    out: MessageVariables = {}
    if Channel.LINKEDIN in channels and draft.linkedin:
        out.update(draft.linkedin.model_dump())
    if Channel.EMAIL in channels and draft.email:
        out.update(draft.email.model_dump())
    return {k: v.strip() for k, v in out.items()}


class WritingLead(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None


class WritingClient(BaseModel):
    name: str
    offer: str
    brand_voice: str = ""
    banned_phrases: list[str] = []
    pain_points: list[str] = []
