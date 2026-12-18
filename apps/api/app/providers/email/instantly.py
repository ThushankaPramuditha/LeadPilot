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
- Stopping one lead: the docs name no "stop" call (PATCH cannot change ``status``;
  an interest-status update is workspace-wide with side effects). We find the lead
  in the campaign (``POST /leads/list`` with ``campaign`` + ``contacts``) and delete
  that campaign lead (``DELETE /leads/{id}``, scope ``leads:delete``), which ends
  its sends. Confirm on a test campaign that the Unibox thread is kept.

Connecting a client's inbox (checked 2026-12-18):

- ``POST /accounts`` (scope ``accounts:create``): ``email``, ``first_name``,
  ``last_name``, ``provider_code`` (1 custom IMAP/SMTP, 2 Google, 3 Microsoft),
  ``imap_username/password/host/port``, ``smtp_username/password/host/port``. Not
  retried: a repeat could add the inbox twice.
- Sending inboxes of a campaign: ``email_list`` on ``GET`` / ``PATCH
  /campaigns/{id}``. The docs do not say whether PATCH replaces or appends, so we
  read the list, add the inbox and send the whole list.
- ``DELETE /accounts/{email}`` removes an inbox.

Webhooks (``parse_webhook``, guide "Webhook events"): ``event_type``, ``timestamp``,
``campaign_id``, ``lead_email``, ``step``, ``email_id``, ``reply_text`` /
``reply_text_snippet``, ``reply_subject``, ``bounce_type``. No signature; the
webhook is created with a custom header carrying our secret. The guide lists
``auto_reply_received`` and ``link_clicked``, the create-webhook enum does not: both
spellings are accepted.
"""

import hashlib
from datetime import datetime
from typing import Any
from urllib.parse import quote

from app.providers.base import (
    EventKind,
    ExternalCampaign,
    InboundEvent,
    InboxSetup,
    OutboundLead,
    PushResult,
)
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
        self._http_once = http or ProviderHTTP(
            self.name, BASE_URL, {"Authorization": f"Bearer {api_key}"}, attempts=1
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
        body = {"campaign": campaign_id, "contacts": [email], "limit": 10}
        data: dict[str, Any] = (await self._http.request("POST", "/leads/list", json=body)).json()
        wanted = email.strip().lower()
        for item in data.get("items") or []:
            if str(item.get("email") or "").strip().lower() == wanted and item.get("id"):
                await self._http.request("DELETE", f"/leads/{item['id']}")

    # ------------------------------------------------------------ inboxes

    async def create_account(self, inbox: InboxSetup) -> None:
        body = {
            "email": inbox.email,
            "first_name": inbox.first_name,
            "last_name": inbox.last_name,
            "provider_code": inbox.provider_code,
            "imap_username": inbox.email,
            "imap_password": inbox.password,
            "imap_host": inbox.imap_host,
            "imap_port": inbox.imap_port,
            "smtp_username": inbox.email,
            "smtp_password": inbox.password,
            "smtp_host": inbox.smtp_host,
            "smtp_port": inbox.smtp_port,
        }
        await self._http_once.request("POST", "/accounts", json=body)

    async def add_account_to_campaign(self, campaign_id: str, email: str) -> None:
        data: dict[str, Any] = (
            await self._http.request("GET", f"/campaigns/{quote(campaign_id)}")
        ).json()
        current = [str(e) for e in (data or {}).get("email_list") or []]
        if email.lower() in {e.lower() for e in current}:
            return
        await self._http.request(
            "PATCH", f"/campaigns/{quote(campaign_id)}", json={"email_list": [*current, email]}
        )

    async def delete_account(self, email: str) -> None:
        await self._http.request("DELETE", f"/accounts/{quote(email)}")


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


KINDS: dict[str, EventKind] = {
    "reply_received": "reply",
    "auto_reply_received": "auto_reply",
    "lead_out_of_office": "auto_reply",
    "email_bounced": "bounce",
    "lead_unsubscribed": "unsubscribe",
    "campaign_completed": "campaign_completed",
}


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_webhook(payload: dict[str, Any]) -> InboundEvent:
    event_type = str(payload.get("event_type") or "").lower()
    basis = "|".join(
        str(payload.get(k))
        for k in ("event_type", "lead_email", "campaign_id", "timestamp", "step", "email_id")
    )
    text = payload.get("reply_text") or payload.get("reply_text_snippet")
    return InboundEvent(
        kind=KINDS.get(event_type, "other"),
        event_type=event_type or "unknown",
        occurred_at=_time(payload.get("timestamp")),
        email=payload.get("lead_email") or None,
        campaign_id=payload.get("campaign_id") or None,
        text=str(text) if text else None,
        subject=payload.get("reply_subject") or None,
        hard_bounce=payload.get("bounce_type") != "soft",
        dedupe_basis=basis,
    )
