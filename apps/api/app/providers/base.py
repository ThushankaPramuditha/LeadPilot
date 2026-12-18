"""Provider protocols — business code depends only on these (§9)."""

from collections.abc import Collection
from datetime import datetime
from typing import Literal, Protocol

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


class SourcingResult(BaseModel):
    leads: list[RawLead] = Field(default_factory=list)
    credits_used: int = 0  # paid data credits spent (Apollo enrichment)
    next_page: int | None = None  # where the next run should resume; None = results exhausted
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


class LoginState(BaseModel):
    """Where a LinkedIn account's connection stands (HeyReach)."""

    state: Literal["connecting", "needs_pin", "connected", "failed"]
    reason: str | None = None  # why it failed, as the provider said
    name: str | None = None  # the profile's name once known
    profile_url: str | None = None


class InboxSetup(BaseModel):
    """An email inbox to add to the sending workspace (Instantly), IMAP/SMTP based.
    Holds the inbox password: never store or log it."""

    email: str
    first_name: str
    last_name: str
    provider_code: int  # Instantly: 1 custom IMAP/SMTP, 2 Google, 3 Microsoft
    password: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int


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


class LinkedInAccounts(Protocol):  # HeyReach: connecting a client's LinkedIn account
    async def connect_account(self, username: str, password: str, proxy_country: str) -> str:
        """Start connecting; returns the account id. Poll ``account_status``."""
        ...

    async def account_status(self, account_id: str) -> LoginState: ...

    async def submit_pin(self, account_id: str, pin: str) -> None: ...

    async def add_accounts_to_campaign(self, campaign_id: str, account_ids: list[str]) -> None:
        """Add sender accounts to a campaign; the ones already there stay."""
        ...

    async def remove_account(self, account_id: str) -> None: ...


class InboxAccounts(Protocol):  # Instantly: connecting a client's inbox
    async def create_account(self, inbox: InboxSetup) -> None: ...

    async def add_account_to_campaign(self, campaign_id: str, email: str) -> None:
        """Add a sending inbox to a campaign; the inboxes already there stay."""
        ...

    async def delete_account(self, email: str) -> None: ...


class EmailSender(Protocol):  # Instantly
    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult: ...

    async def stop_lead(self, campaign_id: str, email: str) -> None:
        """Stop the lead's sequence in this campaign; no error if it is not there."""
        ...

    async def list_campaigns(self) -> list[ExternalCampaign]: ...

    async def check_credentials(self) -> bool: ...
