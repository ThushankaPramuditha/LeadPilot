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
- ``POST /campaign/StopLeadInCampaign`` takes ``campaignId``, ``leadMemberId`` and
  ``leadUrl`` (all required). The member id comes from webhooks (``lead.id``) or from
  ``POST /lead/GetLead`` (``{"profileUrl"}`` → ``linkedin_id``).

Connecting a client's LinkedIn account (Login API, Postman collection 2026-09-16;
"Requires the Account Login API feature" on the HeyReach workspace):

- ``POST /li_account/Connect`` ``{username, password, proxyCountryCode,
  inboxScrapeMode}`` returns ``{linkedInAccountId}`` at once; the login runs in the
  background. Not retried: a repeat would start a second login.
- ``GET /li_account/GetAccountStatus/{id}`` (cached 10 s): ``status``,
  ``failureReason``, ``profile{fullName, profileUrl}``. Only ``Disconnected`` is
  documented as a value; the others are matched loosely (``_login_state``). Confirm
  the exact values with a live connection.
- ``POST /li_account/SubmitPin`` ``{accountId, pin}`` when LinkedIn asks for a code
  (409 if none is awaited).
- ``POST /campaign/AddLinkedInAccountsToCampaign`` ``{campaignId,
  linkedInAccountIds}``: adds senders, keeps the others; per-account results with
  ``errorStatus``. ``DELETE /li_account/RemoveAccount/{id}?force=true`` removes it
  (from active campaigns first).

Webhooks (``parse_webhook``): HeyReach sends no signature and the API cannot set
custom headers, so the secret travels in the URL (``?token=``). Only the
VOICE_NOTE_RECEIVED payload is documented; reply and connection payloads are assumed
to share its envelope (``event_type``, ``lead{id, profile_url, email_address}``,
``campaign{id}``, ``recent_messages[{message, is_reply, creation_time}]``,
``conversation_id``, ``correlation_id``, ``timestamp``). Confirm with a live
webhook; the parser accepts both snake_case and UPPER_CASE event names.
"""

from datetime import datetime
from typing import Any, Literal

from app.providers.base import (
    EventKind,
    ExternalCampaign,
    InboundEvent,
    LoginState,
    OutboundLead,
    PushResult,
)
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
        # Starting a login is not repeated on a retry (it would start a second one).
        self._http_once = http or ProviderHTTP(
            self.name, BASE_URL, {"X-API-KEY": api_key}, attempts=1
        )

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

    async def stop_lead(
        self, campaign_id: str, linkedin_url: str, member_id: str | None = None
    ) -> None:
        member_id = member_id or await self.member_id(linkedin_url)
        body = {
            "campaignId": _int_id(campaign_id, "campaign"),
            "leadMemberId": member_id,
            "leadUrl": linkedin_url,
        }
        await self._http.request("POST", "/campaign/StopLeadInCampaign", json=body)

    # ------------------------------------------------------------ LinkedIn accounts

    async def connect_account(self, username: str, password: str, proxy_country: str) -> str:
        body = {
            "username": username,
            "password": password,
            "proxyCountryCode": proxy_country,
            "inboxScrapeMode": "HeyReachOnly",
        }
        data: dict[str, Any] = (
            await self._http_once.request("POST", "/li_account/Connect", json=body)
        ).json()
        account_id = data.get("linkedInAccountId") if isinstance(data, dict) else None
        if account_id is None:
            raise ProviderError(self.name, "HeyReach did not return an account id")
        return str(account_id)

    async def account_status(self, account_id: str) -> LoginState:
        data: dict[str, Any] = (
            await self._http.request(
                "GET", f"/li_account/GetAccountStatus/{_int_id(account_id, 'account')}"
            )
        ).json()
        profile = data.get("profile") or {}
        return LoginState(
            state=_login_state(str(data.get("status") or ""), data.get("failureReason")),
            reason=(str(data["failureReason"])[:300] if data.get("failureReason") else None),
            name=profile.get("fullName") or None,
            profile_url=profile.get("profileUrl") or None,
        )

    async def submit_pin(self, account_id: str, pin: str) -> None:
        body = {"accountId": _int_id(account_id, "account"), "pin": pin}
        await self._http_once.request("POST", "/li_account/SubmitPin", json=body)

    async def add_accounts_to_campaign(self, campaign_id: str, account_ids: list[str]) -> None:
        body = {
            "campaignId": _int_id(campaign_id, "campaign"),
            "linkedInAccountIds": [_int_id(a, "account") for a in account_ids],
        }
        data: dict[str, Any] = (
            await self._http.request("POST", "/campaign/AddLinkedInAccountsToCampaign", json=body)
        ).json()
        for result in (data or {}).get("linkedInAccountAdditionResults") or []:
            status = result.get("errorStatus")
            if not result.get("success") and status != "AccountAlreadyAssignedToThisCampaign":
                raise ProviderError(self.name, f"could not add the account: {status}")

    async def remove_account(self, account_id: str) -> None:
        await self._http.request(
            "DELETE",
            f"/li_account/RemoveAccount/{_int_id(account_id, 'account')}",
            params={"force": "true"},
        )

    async def member_id(self, linkedin_url: str) -> str:
        data: dict[str, Any] = (
            await self._http.request("POST", "/lead/GetLead", json={"profileUrl": linkedin_url})
        ).json()
        member = data.get("linkedin_id") if isinstance(data, dict) else None
        if not member:
            raise ProviderError(self.name, "HeyReach does not know this LinkedIn profile")
        return str(member)


def _login_state(
    status: str, failure: object
) -> Literal["connecting", "needs_pin", "connected", "failed"]:
    """HeyReach's login status, read loosely (only "Disconnected" is documented)."""
    s = status.replace("_", "").replace(" ", "").lower()
    if "pin" in s or "verif" in s or "2fa" in s or "twofactor" in s:
        return "needs_pin"
    if s in {"connected", "active", "loggedin", "success", "succeeded"}:
        return "connected"
    if failure or any(w in s for w in ("disconnect", "fail", "error", "invalid", "denied")):
        return "failed"
    return "connecting"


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


REPLY_EVENTS = {"message_reply_received", "every_message_reply_received", "inmail_reply_received"}
KINDS: dict[str, EventKind] = {
    **dict.fromkeys(REPLY_EVENTS, "reply"),
    "connection_request_accepted": "connection_accepted",
    "campaign_completed": "campaign_completed",
}


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def parse_webhook(payload: dict[str, Any]) -> InboundEvent:
    event_type = str(payload.get("event_type") or payload.get("eventType") or "").lower()
    lead = _obj(payload.get("lead"))
    campaign = _obj(payload.get("campaign"))
    messages = [m for m in payload.get("recent_messages") or [] if isinstance(m, dict)]
    replies = [m for m in messages if m.get("is_reply")]
    latest = max(replies, key=lambda m: str(m.get("creation_time") or ""), default=None)

    kind = KINDS.get(event_type, "other")
    if kind == "reply" and payload.get("conversation_id") and latest is not None:
        # Both reply event types can fire for one first reply: dedupe on the message.
        basis = f"reply|{payload['conversation_id']}|{latest.get('creation_time')}"
    elif payload.get("correlation_id"):
        basis = f"id|{payload['correlation_id']}"
    else:
        basis = (
            "|".join(
                str(x)
                for x in (event_type, lead.get("id"), lead.get("profile_url"), campaign.get("id"))
            )
            + f"|{payload.get('timestamp')}"
        )
    return InboundEvent(
        kind=kind,
        event_type=event_type or "unknown",
        occurred_at=_time(payload.get("timestamp")),
        email=_str(lead.get("email_address") or lead.get("custom_email")),
        linkedin_url=_str(lead.get("profile_url")),
        member_id=_str(lead.get("id")),
        campaign_id=_str(campaign.get("id")),
        text=_str(latest.get("message")) if latest else None,
        dedupe_basis=basis,
    )
