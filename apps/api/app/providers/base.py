"""Provider protocols — business code depends only on these (§9)."""

from collections.abc import Collection
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from app.models.enums import EmailStatus


class ClientProfile(BaseModel):
    """What a lead source searches for: the structured part of the client's ICP."""

    titles: list[str] = []
    seniorities: list[str] = []  # services.scoring.SENIORITIES keys
    industries: list[str] = []
    company_size_min: int | None = None
    company_size_max: int | None = None
    locations: list[str] = []
    # Hiring signal: only companies with open job posts for these roles.
    hiring_job_titles: list[str] = []
    hiring_within_days: int | None = None
    hiring_min_jobs: int | None = None
    # Leads at companies hiring for these roles (a source of its own; does not narrow
    # the other searches): job posts within ``hiring_leads_days``.
    hiring_leads_titles: list[str] = []
    hiring_leads_days: int | None = None
    # Funding signal: only companies that raised money in the last N days.
    funding_within_days: int | None = None
    funding_min_amount: int | None = None  # USD, latest round
    # Tech stack signal: tool names (the adapter maps them to its own ids).
    tech_uses_any: list[str] = []
    tech_not_using: list[str] = []


class RawLead(BaseModel):
    """A person as a source returned them, before normalisation and dedupe."""

    source_ref: str  # stable id at the source, e.g. "apollo:<person id>"
    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    email: str | None = None
    # The source's own verdict, already mapped. VALID only when the source verified it.
    email_status: EmailStatus = EmailStatus.UNKNOWN
    linkedin_url: str | None = None
    seniority: str | None = None
    industry: str | None = None
    company_size: int | None = None
    location: str | None = None
    organization_id: str | None = None  # the source's company id, for company look-ups
    company_linkedin_url: str | None = None  # the company's LinkedIn page
    technologies: list[str] = []  # the company's tools, when the source knows them
    role_started: str | None = None  # start of the current job (YYYY-MM-DD), when known
    signals: list[dict[str, Any]] = []  # schemas.lead.LeadSignal dicts


class SourcingResult(BaseModel):
    leads: list[RawLead] = Field(default_factory=list)
    credits_used: int = 0  # paid data credits spent (Apollo enrichment)
    next_page: int | None = None  # where the next run should resume; None = results exhausted
    next_token: str | None = None  # the same, for sources that page by an opaque cursor
    total_available: int | None = None  # matches the source reports for this search
    # Set when a paid call failed part-way: ``leads`` still holds what was already paid for.
    error: str | None = None
    out_of_credits: bool = False


class OutboundLead(BaseModel):
    """A lead as pushed to a sending tool: identity plus the §10.1 variables."""

    ref: str  # our message-set id; lets a push be matched back and kept idempotent
    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None
    email: str | None = None
    linkedin_url: str | None = None
    location: str | None = None
    variables: dict[str, str]


class PushResult(BaseModel):
    """Counts as the provider reported them for one batch. A batch that returns at all
    was accepted; leads already in the campaign count as ``skipped``, not failures."""

    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0


EventKind = Literal[
    "reply",  # the lead wrote back
    "auto_reply",  # out of office / automatic answer: stored, no status change
    "bounce",
    "unsubscribe",
    "connection_accepted",
    "campaign_completed",
    "other",  # stored only
]


class InboundEvent(BaseModel):
    """A provider webhook, normalised by the provider's ``parse_webhook`` (§10.5)."""

    kind: EventKind
    event_type: str  # the provider's own name, lowercase
    occurred_at: datetime | None = None
    email: str | None = None  # lead identity as the provider sent it (not normalised)
    linkedin_url: str | None = None
    member_id: str | None = None  # HeyReach leadMemberId
    campaign_id: str | None = None
    text: str | None = None  # reply text: lead content, never log it
    subject: str | None = None
    hard_bounce: bool = True
    dedupe_basis: str  # identifies the event at the provider; hashed into dedupe_key


class ExternalCampaign(BaseModel):
    """A campaign in HeyReach or Instantly, as listed for campaign mapping."""

    id: str
    name: str
    status: str | None = None  # provider's status, normalised to lowercase words
    account_ids: list[str] = []  # HeyReach: LinkedIn sender accounts on the campaign


class CredentialCheck(Protocol):
    async def check_credentials(self) -> bool:
        """True if the key works, False if the provider rejects it.

        Raises ``ProviderUnavailable`` when the provider cannot be reached, and
        ``ProviderError`` when it refuses for another reason (e.g. no paid plan).
        """
        ...


class LeadSource(Protocol):
    name: str

    async def search(
        self,
        client: ClientProfile,
        limit: int,
        *,
        start_page: int = 1,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        """Up to ``limit`` new people. People in ``exclude_refs`` are skipped before any
        paid call; the search resumes at ``start_page`` (from the previous run)."""
        ...

    async def people_at(
        self, profile: ClientProfile, domain: str, limit: int, exclude_refs: Collection[str] = ()
    ) -> SourcingResult:
        """Up to ``limit`` people at one company (by website domain) who match the
        profile's person filters."""
        ...

    async def match_linkedin(self, profile_urls: list[str]) -> tuple[list[RawLead], int]:
        """Up to 10 people looked up by LinkedIn profile URL: the matches (with their
        company) and the credits spent. Nobody found costs nothing."""
        ...


class EmailVerifier(Protocol):
    async def verify(self, emails: list[str]) -> dict[str, EmailStatus]:
        """Verdict per email. Raises ``ProviderAuthError`` for a bad key and
        ``ProviderOutOfCredits`` when the account is empty."""
        ...


class CampaignSource(Protocol):
    async def list_campaigns(self) -> list[ExternalCampaign]: ...


class LinkedInSender(Protocol):  # HeyReach
    async def add_leads(
        self, campaign_id: str, account_id: str | None, leads: list[OutboundLead]
    ) -> PushResult: ...  # max 100 per call

    async def stop_lead(
        self, campaign_id: str, linkedin_url: str, member_id: str | None = None
    ) -> None:
        """Stop the lead's sequence. ``member_id`` (from webhooks) saves a lookup."""
        ...

    async def list_campaigns(self) -> list[ExternalCampaign]: ...

    async def check_credentials(self) -> bool: ...


class EmailSender(Protocol):  # Instantly
    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult: ...

    async def stop_lead(self, campaign_id: str, email: str) -> None:
        """Stop the lead's sequence in this campaign; no error if it is not there."""
        ...

    async def list_campaigns(self) -> list[ExternalCampaign]: ...

    async def check_credentials(self) -> bool: ...
