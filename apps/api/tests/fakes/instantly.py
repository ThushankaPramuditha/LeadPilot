"""Fake Instantly adapter (EmailSender)."""

from app.providers.base import OutboundLead, PushResult
from tests.fakes.heyreach import FakeHeyReach


class FakeInstantly(FakeHeyReach):
    name = "instantly"

    async def add_leads(  # type: ignore[override]
        self, campaign_id: str, leads: list[OutboundLead]
    ) -> PushResult:
        return self._push(campaign_id, None, leads)

    async def stop_lead(self, campaign_id: str, email: str) -> None:  # type: ignore[override]
        self._stop(campaign_id, email, None)
