"""Instantly adapter (email). Docs: https://developer.instantly.ai/ (API v2, checked 2026-12-17).

- Base URL ``https://api.instantly.ai/api/v2``, header ``Authorization: Bearer <key>``.
- ``GET /campaigns?limit=1..100&starting_after=<cursor>`` lists campaigns; the
  response has ``items`` and ``next_starting_after``. 401 = bad or revoked key,
  402 = workspace has no paid plan. Needs scope ``campaigns:read``.
- There is no dedicated "check key" endpoint; listing one campaign is the cheapest check.

- ``POST /leads/add`` (scope ``leads:create``): up to 1000 leads per call, each needs
  an email; ``custom_variables`` values are strings. We send ``skip_if_in_campaign``
  and an ``idempotency_key`` derived from the leads' refs, so a retried or repeated
  batch adds nobody twice. The response counts uploaded, duplicated, skipped,
  blocklisted and invalid leads.
- Stopping a lead's sequence is not clearly documented (interest status vs delete):
  built and checked with webhooks (milestone 9).
"""

import hashlib
from typing import Any

from app.providers.base import ExternalCampaign, OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderHTTP

BASE_URL = "https://api.instantly.ai/api/v2"
PAGE_SIZE = 100
MAX_PAGES = 50
MAX_PUSH = 1000  # leads per /leads/add call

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
        if len(leads) > MAX_PUSH:
            raise ValueError(f"at most {MAX_PUSH} leads per call")
        if any(not lead.email for lead in leads):
            raise ValueError("every lead pushed to Instantly needs an email")
        body = {
            "campaign_id": campaign_id,
            "leads": [_lead(lead) for lead in leads],
            "skip_if_in_campaign": True,
            "verify_leads_on_import": False,  # already verified (MillionVerifier)
            "idempotency_key": idempotency_key(campaign_id, leads),
        }
        data: dict[str, Any] = (await self._http.request("POST", "/leads/add", json=body)).json()

        def count(*keys: str) -> int:
            return sum(int(data.get(k) or 0) for k in keys)

        return PushResult(
            added=count("leads_uploaded"),
            skipped=count("duplicated_leads", "skipped_count", "duplicate_email_count"),
            failed=count("in_blocklist", "invalid_email_count", "incomplete_count"),
        )

    async def stop_lead(self, campaign_id: str, email: str) -> None:
        raise NotImplementedError("Instantly stop is built with webhooks (milestone 9)")


def idempotency_key(campaign_id: str, leads: list[OutboundLead]) -> str:
    refs = ",".join(sorted(lead.ref for lead in leads))
    return "lp-" + hashlib.sha256(f"{campaign_id}|{refs}".encode()).hexdigest()[:60]


def _lead(lead: OutboundLead) -> dict[str, Any]:
    fields = {
        "email": lead.email,
        "first_name": lead.first_name,
        "last_name": lead.last_name,
        "company_name": lead.company_name,
        "job_title": lead.title,
    }
    return {
        **{k: v for k, v in fields.items() if v},
        "custom_variables": dict(lead.variables),
    }


def _campaign(item: dict[str, Any]) -> ExternalCampaign:
    status = item.get("status")
    return ExternalCampaign(
        id=str(item["id"]),
        name=str(item.get("name") or item["id"]),
        status=STATUSES.get(status, str(status)) if status is not None else None,
    )
