"""HeyReach adapter (LinkedIn). Docs: https://docs.heyreach.io/ (checked 2026-12-17).

- Base URL ``https://api.heyreach.io/api/public``, header ``X-API-KEY: <key>``.
- 300 requests/minute per key, 429 above that.
- ``GET /auth/CheckApiKey``: 200 if the key is valid, 401 if not.
- ``POST /campaign/GetAll``: up to 100 campaigns per page; body carries offset/limit.
- ``POST /campaign/AddLeadsToCampaignV2``: up to 100 leads per call, each paired with
  a LinkedIn sender account (integer id). Every lead field is sent (``""`` when
  unknown). ``customUserFields`` names may only hold letters, digits and ``_`` (our
  §10.1 names do). Response: ``addedLeadsCount``, ``updatedLeadsCount``,
  ``failedLeadsCount``. A lead already in the campaign is reported as updated.
  Not documented and to confirm with a live account: the answer for a DRAFT campaign.
- ``POST /campaign/StopLeadInCampaign`` needs the lead's HeyReach ``leadMemberId``,
  which arrives with webhook events: built with webhooks (milestone 9).
"""

from typing import Any

from app.providers.base import ExternalCampaign, OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderError, ProviderHTTP

BASE_URL = "https://api.heyreach.io/api/public"
PAGE_SIZE = 100
MAX_PAGES = 50
MAX_PUSH = 100  # leads per AddLeadsToCampaignV2 call
MAX_FIELD = 2048  # documented for custom field values on UpdateLeadCustomFields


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
        if not account_id:
            raise ProviderError(self.name, "the campaign mapping has no LinkedIn sender account")
        if len(leads) > MAX_PUSH:
            raise ValueError(f"at most {MAX_PUSH} leads per call")
        body = {
            "campaignId": _int_id(campaign_id, "campaign"),
            "accountLeadPairs": [
                {"linkedInAccountId": _int_id(account_id, "account"), "lead": _lead(lead)}
                for lead in leads
            ],
            "resumeFinishedCampaign": False,
            "resumePausedCampaign": False,
        }
        data: dict[str, Any] = (
            await self._http.request("POST", "/campaign/AddLeadsToCampaignV2", json=body)
        ).json()
        return PushResult(
            added=int(data.get("addedLeadsCount") or 0),
            updated=int(data.get("updatedLeadsCount") or 0),
            failed=int(data.get("failedLeadsCount") or 0),
        )

    async def stop_lead(self, campaign_id: str, linkedin_url: str) -> None:
        raise NotImplementedError("HeyReach stop is built with webhooks (milestone 9)")


def _campaign(item: dict[str, Any]) -> ExternalCampaign:
    status = item.get("status")
    return ExternalCampaign(
        id=str(item["id"]),
        name=str(item.get("name") or f"Campaign {item['id']}"),
        status=str(status).lower() if status is not None else None,
        account_ids=[str(a) for a in item.get("campaignAccountIds") or []],
    )


def _int_id(value: str, what: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ProviderError("heyreach", f"{what} id {value!r} is not a HeyReach id") from None


def _lead(lead: OutboundLead) -> dict[str, Any]:
    return {
        "firstName": lead.first_name or "",
        "lastName": lead.last_name or "",
        "location": lead.location or "",
        "summary": "",
        "companyName": lead.company_name or "",
        "position": lead.title or "",
        "about": "",
        "emailAddress": lead.email or "",
        "profileUrl": lead.linkedin_url or "",
        "customUserFields": [
            {"name": name, "value": value[:MAX_FIELD]} for name, value in lead.variables.items()
        ],
    }
