"""Provider protocols — business code depends only on these (§9)."""

from typing import Protocol

from pydantic import BaseModel

from app.models.enums import EmailStatus


class ClientProfile(BaseModel): ...


class RawLead(BaseModel): ...


class OutboundLead(BaseModel):
    variables: dict[str, str]


class PushResult(BaseModel): ...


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

    async def search(self, client: ClientProfile, limit: int) -> list[RawLead]: ...


class EmailVerifier(Protocol):
    async def verify(self, emails: list[str]) -> dict[str, EmailStatus]: ...


class CampaignSource(Protocol):
    async def list_campaigns(self) -> list[ExternalCampaign]: ...


class LinkedInSender(Protocol):  # HeyReach
    async def add_leads(
        self, campaign_id: str, account_id: str | None, leads: list[OutboundLead]
    ) -> PushResult: ...  # max 100 per call

    async def stop_lead(self, campaign_id: str, linkedin_url: str) -> None: ...

    async def list_campaigns(self) -> list[ExternalCampaign]: ...

    async def check_credentials(self) -> bool: ...


class EmailSender(Protocol):  # Instantly
    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult: ...

    async def stop_lead(self, campaign_id: str, email: str) -> None: ...

    async def list_campaigns(self) -> list[ExternalCampaign]: ...

    async def check_credentials(self) -> bool: ...
