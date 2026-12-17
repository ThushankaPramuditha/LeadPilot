"""Instantly adapter (email). Docs: https://developer.instantly.ai/ (API v2, checked 2026-12-17).

- Base URL ``https://api.instantly.ai/api/v2``, header ``Authorization: Bearer <key>``.
- ``GET /campaigns?limit=1..100&starting_after=<cursor>`` lists campaigns; the
  response has ``items`` and ``next_starting_after``. 401 = bad or revoked key,
  402 = workspace has no paid plan. Needs scope ``campaigns:read``.
- There is no dedicated "check key" endpoint; listing one campaign is the cheapest check.

Pushing (``POST /leads/add``, up to 1000 per call) and stopping leads are built with
the orchestrator (milestone 8).
"""

from typing import Any

from app.providers.base import ExternalCampaign, OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderHTTP

BASE_URL = "https://api.instantly.ai/api/v2"
PAGE_SIZE = 100
MAX_PAGES = 50

# Campaign status codes (API v2 schema).
STATUSES = {
    0: "draft",
    1: "active",
    2: "paused",
    3: "completed",
    4: "running_subsequences",
    -99: "account_suspended",
    -1: "accounts_unhealthy",
    -2: "bounce_protect",
}


class InstantlyClient:
    name = "instantly"

    def __init__(self, api_key: str, http: ProviderHTTP | None = None) -> None:
        self._http = http or ProviderHTTP(
            self.name, BASE_URL, {"Authorization": f"Bearer {api_key}"}
        )

    async def check_credentials(self) -> bool:
        try:
            await self._http.request("GET", "/campaigns", params={"limit": 1})
        except ProviderAuthError:
            return False
        return True

    async def list_campaigns(self) -> list[ExternalCampaign]:
        campaigns: list[ExternalCampaign] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            params: dict[str, Any] = {"limit": PAGE_SIZE}
            if cursor:
                params["starting_after"] = cursor
            data: dict[str, Any] = (
                await self._http.request("GET", "/campaigns", params=params)
            ).json()
            campaigns.extend(_campaign(item) for item in data.get("items") or [])
            next_cursor = data.get("next_starting_after")
            if not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return campaigns

    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult:
        raise NotImplementedError("Instantly push is built in milestone 8")

    async def stop_lead(self, campaign_id: str, email: str) -> None:
        raise NotImplementedError("Instantly stop is built in milestone 8")


def _campaign(item: dict[str, Any]) -> ExternalCampaign:
    status = item.get("status")
    return ExternalCampaign(
        id=str(item["id"]),
        name=str(item.get("name") or item["id"]),
        status=STATUSES.get(status, str(status)) if status is not None else None,
    )
