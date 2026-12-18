"""Fake Instantly adapter (EmailSender)."""

from app.providers.base import InboxSetup, OutboundLead, PushResult
from tests.fakes.heyreach import FakeHeyReach


class FakeInstantly(FakeHeyReach):
    name = "instantly"

    async def add_leads(  # type: ignore[override]
        self, campaign_id: str, leads: list[OutboundLead]
    ) -> PushResult:
        return self._push(campaign_id, None, leads)

    async def stop_lead(self, campaign_id: str, email: str) -> None:  # type: ignore[override]
        self._stop(campaign_id, email, None)

    async def create_account(self, inbox: InboxSetup) -> None:
        self.state.calls.append("create_account")
        if self.state.connect_error is not None:
            raise self.state.connect_error
        self.state.inboxes.append(inbox)

    async def add_account_to_campaign(self, campaign_id: str, email: str) -> None:
        self.state.campaign_accounts.append((campaign_id, email))

    async def delete_account(self, email: str) -> None:
        self.state.removed.append(email)
