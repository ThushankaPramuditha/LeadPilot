"""HeyReach adapter (LinkedIn). Docs: https://docs.heyreach.io/ (checked 2026-12-17).

- Base URL ``https://api.heyreach.io/api/public``, header ``X-API-KEY: <key>``.
- 300 requests/minute per key, 429 above that.
- ``GET /auth/CheckApiKey``: 200 if the key is valid, 401 if not.
- ``POST /campaign/GetAll``: up to 100 campaigns per page; body carries offset/limit.

Pushing and stopping leads (``AddLeadsToCampaignV2``, ``StopLeadInCampaign``) are
built with the orchestrator (milestone 8).
"""

from typing import Any

from app.providers.base import ExternalCampaign, OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderHTTP

BASE_URL = "https://api.heyreach.io/api/public"
PAGE_SIZE = 100
MAX_PAGES = 50


class HeyReachClient:
    name = "heyreach"

    def __init__(self, api_key: str, http: ProviderHTTP | None = None) -> None:
        self._http = http or ProviderHTTP(self.name, BASE_URL, {"X-API-KEY": api_key})

    async def check_credentials(self) -> bool:
        try:
            await self._http.request("GET", "/auth/CheckApiKey")
        except ProviderAuthError:
            return False
        return True

    async def list_campaigns(self) -> list[ExternalCampaign]:
        campaigns: dict[str, ExternalCampaign] = {}
        for page in range(MAX_PAGES):
            body = {
                "offset": page * PAGE_SIZE,
                "limit": PAGE_SIZE,
                "keyword": "",
                "statuses": [],
                "accountIds": [],
            }
            data: dict[str, Any] = (
                await self._http.request("POST", "/campaign/GetAll", json=body)
            ).json()
            items = data.get("items") or []
            new = [_campaign(item) for item in items if str(item.get("id")) not in campaigns]
            for campaign in new:
                campaigns[campaign.id] = campaign
            total = int(data.get("totalCount") or 0)
            # Stop on a short page, a repeated page, or once totalCount is reached.
            if len(items) < PAGE_SIZE or not new or (total and len(campaigns) >= total):
                break
        return list(campaigns.values())

    async def add_leads(
        self, campaign_id: str, account_id: str | None, leads: list[OutboundLead]
    ) -> PushResult:
        raise NotImplementedError("HeyReach push is built in milestone 8")

    async def stop_lead(self, campaign_id: str, linkedin_url: str) -> None:
        raise NotImplementedError("HeyReach stop is built in milestone 8")


def _campaign(item: dict[str, Any]) -> ExternalCampaign:
    status = item.get("status")
    return ExternalCampaign(
        id=str(item["id"]),
        name=str(item.get("name") or f"Campaign {item['id']}"),
        status=str(status).lower() if status is not None else None,
        account_ids=[str(a) for a in item.get("campaignAccountIds") or []],
    )
