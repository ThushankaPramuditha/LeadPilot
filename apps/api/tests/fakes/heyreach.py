"""Fake HeyReach adapter (LinkedInSender)."""

from app.providers.base import ExternalCampaign, OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderUnavailable
from tests.fakes.providers import FakeProviderState


class FakeHeyReach:
    name = "heyreach"

    def __init__(self, api_key: str, state: FakeProviderState) -> None:
        self.api_key = api_key
        self.state = state

    async def check_credentials(self) -> bool:
        return self.state.check(self.api_key)

    async def list_campaigns(self) -> list[ExternalCampaign]:
        self.state.calls.append("list_campaigns")
        if self.state.unavailable:
            raise ProviderUnavailable(self.name, "fake outage")
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        return list(self.state.campaigns)

    async def add_leads(
        self, campaign_id: str, account_id: str | None, leads: list[OutboundLead]
    ) -> PushResult:
        return self._push(campaign_id, account_id, leads)

    def _push(
        self, campaign_id: str, account_id: str | None, leads: list[OutboundLead]
    ) -> PushResult:
        self.state.calls.append("add_leads")
        if self.state.push_error is not None:
            raise self.state.push_error
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        self.state.pushes.append((campaign_id, account_id, leads))
        return PushResult(added=len(leads))

    async def stop_lead(
        self, campaign_id: str, linkedin_url: str, member_id: str | None = None
    ) -> None:
        self._stop(campaign_id, linkedin_url, member_id)

    def _stop(self, campaign_id: str, who: str, member_id: str | None) -> None:
        self.state.calls.append("stop_lead")
        if self.state.stop_error is not None:
            raise self.state.stop_error
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        self.state.stops.append((campaign_id, who, member_id))
