"""Provider adapters against recorded-style payloads (respx; no network)."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.providers.base import OutboundLead
from app.providers.email.instantly import BASE_URL as IN
from app.providers.email.instantly import InstantlyClient, idempotency_key
from app.providers.http import ProviderError, ProviderHTTP, ProviderUnavailable
from app.providers.linkedin.heyreach import BASE_URL as HR
from app.providers.linkedin.heyreach import HeyReachClient
from app.providers.sources.apollo import BASE_URL as AP
from app.providers.sources.apollo import ApolloClient

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def fixture(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


async def _no_sleep(_: float) -> None:
    return None


def _fast_http(provider: str, base: str, headers: dict[str, str]) -> ProviderHTTP:
    return ProviderHTTP(provider, base, headers, attempts=3, sleep=_no_sleep)


# ---------------------------------------------------------------- HeyReach


@respx.mock
async def test_heyreach_check_credentials_sends_key_header() -> None:
    route = respx.get(f"{HR}/auth/CheckApiKey").respond(200)
    assert await HeyReachClient("hr-key-123").check_credentials() is True
    assert route.calls.last.request.headers["X-API-KEY"] == "hr-key-123"


@respx.mock
async def test_heyreach_rejected_key_returns_false() -> None:
    respx.get(f"{HR}/auth/CheckApiKey").respond(401, json={"title": "Unauthorized"})
    assert await HeyReachClient("bad").check_credentials() is False


@respx.mock
async def test_heyreach_list_campaigns_maps_fields() -> None:
    route = respx.post(f"{HR}/campaign/GetAll").respond(
        200, json=fixture("heyreach/campaigns_page.json")
    )
    campaigns = await HeyReachClient("k").list_campaigns()

    assert [(c.id, c.name, c.status, c.account_ids) for c in campaigns] == [
        ("235", "Q1 founders outreach", "in_progress", ["123"]),
        ("236", "Agency owners", None, ["123", "456"]),
    ]
    body = json.loads(route.calls.last.request.content)
    assert body == {"offset": 0, "limit": 100, "keyword": "", "statuses": [], "accountIds": []}


@respx.mock
async def test_heyreach_list_campaigns_pages_until_short_page() -> None:
    def page(request: httpx.Request) -> httpx.Response:
        offset = json.loads(request.content)["offset"]
        count = 100 if offset == 0 else 3
        items = [{"id": offset + i, "name": f"c{offset + i}"} for i in range(count)]
        return httpx.Response(200, json={"totalCount": "103", "items": items})

    route = respx.post(f"{HR}/campaign/GetAll").mock(side_effect=page)
    campaigns = await HeyReachClient("k").list_campaigns()
    assert len(campaigns) == 103 and route.call_count == 2


@respx.mock
async def test_heyreach_retries_429_then_gives_up() -> None:
    route = respx.get(f"{HR}/auth/CheckApiKey").respond(429, headers={"retry-after": "1"})
    client = HeyReachClient("k", http=_fast_http("heyreach", HR, {"X-API-KEY": "k"}))
    with pytest.raises(ProviderUnavailable):
        await client.check_credentials()
    assert route.call_count == 3


@respx.mock
async def test_heyreach_recovers_after_server_error() -> None:
    route = respx.get(f"{HR}/auth/CheckApiKey")
    route.side_effect = [httpx.Response(502), httpx.ConnectError("boom"), httpx.Response(200)]
    client = HeyReachClient("k", http=_fast_http("heyreach", HR, {"X-API-KEY": "k"}))
    assert await client.check_credentials() is True
    assert route.call_count == 3


# ---------------------------------------------------------------- Instantly


@respx.mock
async def test_instantly_check_uses_bearer_and_limit_one() -> None:
    route = respx.get(f"{IN}/campaigns").respond(200, json={"items": []})
    assert await InstantlyClient("in-key-456").check_credentials() is True
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer in-key-456"
    assert request.url.params["limit"] == "1"


@respx.mock
async def test_instantly_bad_key_and_unpaid_workspace() -> None:
    respx.get(f"{IN}/campaigns").respond(
        401, json={"statusCode": 401, "error": "Unauthorized", "message": "Invalid API key"}
    )
    assert await InstantlyClient("bad").check_credentials() is False

    respx.get(f"{IN}/campaigns").respond(
        402, json={"statusCode": 402, "message": "Workspace has no active paid plan"}
    )
    with pytest.raises(ProviderError, match="no active paid plan") as info:
        await InstantlyClient("k").check_credentials()
    assert info.value.status_code == 402


@respx.mock
async def test_instantly_list_campaigns_follows_cursor() -> None:
    def page(request: httpx.Request) -> httpx.Response:
        after = request.url.params.get("starting_after")
        name = "instantly/campaigns_page2.json" if after else "instantly/campaigns_page1.json"
        return httpx.Response(200, json=fixture(name))

    route = respx.get(f"{IN}/campaigns").mock(side_effect=page)
    campaigns = await InstantlyClient("k").list_campaigns()

    assert [(c.name, c.status) for c in campaigns] == [
        ("Cold - SaaS founders", "active"),
        ("Cold - agencies", "draft"),
    ]
    assert route.call_count == 2
    assert route.calls[1].request.url.params["starting_after"] == campaigns[0].id


# ---------------------------------------------------------------- Apollo


@respx.mock
async def test_apollo_health_check() -> None:
    route = respx.get(f"{AP}/auth/health").respond(200, json=fixture("apollo/auth_health.json"))
    assert await ApolloClient("ap-key").check_credentials() is True
    assert route.calls.last.request.headers["x-api-key"] == "ap-key"

    respx.get(f"{AP}/auth/health").respond(200, json={"healthy": True, "is_logged_in": False})
    assert await ApolloClient("ap-key").check_credentials() is False

    respx.get(f"{AP}/auth/health").respond(401, json={"error": "Invalid access credentials."})
    assert await ApolloClient("ap-key").check_credentials() is False


# ---------------------------------------------------------------- pushing (milestone 8)

ANA = OutboundLead(
    ref="set-1",
    first_name="Ana",
    last_name="Perez",
    title="VP of Sales",
    company_name="Northwind",
    email="ana@northwind.example",
    linkedin_url="https://www.linkedin.com/in/ana-perez",
    variables={"li_invite": "Hi Ana", "li_msg_1": "Thanks for connecting"},
)


@respx.mock
async def test_heyreach_add_leads_v2_body_and_counts() -> None:
    route = respx.post(f"{HR}/campaign/AddLeadsToCampaignV2").respond(
        200, json=fixture("heyreach/add_leads_v2.json")
    )
    result = await HeyReachClient("k").add_leads(
        "235", "77", [ANA, ANA.model_copy(update={"ref": "set-2"})]
    )

    assert (result.added, result.updated, result.failed) == (1, 1, 0)
    body = json.loads(route.calls.last.request.content)
    assert body["campaignId"] == 235 and body["resumePausedCampaign"] is False
    pair = body["accountLeadPairs"][0]
    assert pair["linkedInAccountId"] == 77
    lead = pair["lead"]
    assert lead["profileUrl"] == "https://www.linkedin.com/in/ana-perez"
    assert lead["position"] == "VP of Sales" and lead["summary"] == ""
    assert lead["customUserFields"] == [
        {"name": "li_invite", "value": "Hi Ana"},
        {"name": "li_msg_1", "value": "Thanks for connecting"},
    ]


async def test_heyreach_add_leads_needs_a_numeric_sender_account() -> None:
    with pytest.raises(ProviderError, match="sender account"):
        await HeyReachClient("k").add_leads("235", None, [ANA])
    with pytest.raises(ProviderError, match="not a HeyReach id"):
        await HeyReachClient("k").add_leads("235", "abc", [ANA])


@respx.mock
async def test_instantly_add_leads_body_counts_and_idempotency() -> None:
    route = respx.post(f"{IN}/leads/add").respond(200, json=fixture("instantly/leads_add.json"))
    email_ana = ANA.model_copy(
        update={"variables": {"email_1_subject": "Northwind", "email_1_body": "Hi"}}
    )
    result = await InstantlyClient("k").add_leads("camp-uuid", [email_ana])

    assert (result.added, result.skipped, result.failed) == (1, 1, 0)
    body = json.loads(route.calls.last.request.content)
    assert body["campaign_id"] == "camp-uuid" and body["skip_if_in_campaign"] is True
    assert body["idempotency_key"] == idempotency_key("camp-uuid", [email_ana])
    assert len(body["idempotency_key"]) <= 128
    [lead] = body["leads"]
    assert lead["email"] == "ana@northwind.example" and lead["job_title"] == "VP of Sales"
    assert lead["custom_variables"] == {"email_1_subject": "Northwind", "email_1_body": "Hi"}
    assert "linkedin_url" not in lead  # the item schema allows no extra fields


def test_instantly_idempotency_key_ignores_order() -> None:
    a, b = ANA, ANA.model_copy(update={"ref": "set-2"})
    assert idempotency_key("c", [a, b]) == idempotency_key("c", [b, a])
    assert idempotency_key("c", [a]) != idempotency_key("c", [b])


async def test_instantly_add_leads_requires_email() -> None:
    with pytest.raises(ValueError, match="needs an email"):
        await InstantlyClient("k").add_leads("c", [ANA.model_copy(update={"email": None})])


# ---------------------------------------------------------------- connecting accounts


@respx.mock
async def test_heyreach_connect_account_is_sent_once_and_returns_the_id() -> None:
    route = respx.post(f"{HR}/li_account/Connect").respond(200, json={"linkedInAccountId": 4242})
    account_id = await HeyReachClient("k").connect_account("me@acme.test", "pw", "GB")
    assert account_id == "4242"
    body = json.loads(route.calls.last.request.content)
    assert body == {
        "username": "me@acme.test",
        "password": "pw",
        "proxyCountryCode": "GB",
        "inboxScrapeMode": "HeyReachOnly",
    }

    route.respond(503)
    with pytest.raises(ProviderUnavailable):
        await HeyReachClient("k").connect_account("me@acme.test", "pw", "GB")
    assert route.call_count == 2  # no retry: a retry would start a second login


@pytest.mark.parametrize(
    ("status", "reason", "state"),
    [
        ("Connected", None, "connected"),
        ("RequiresPin", None, "needs_pin"),
        ("AwaitingVerification", None, "needs_pin"),
        ("Disconnected", None, "failed"),
        ("Connecting", None, "connecting"),
        ("InProgress", "Wrong password", "failed"),
    ],
)
@respx.mock
async def test_heyreach_account_status(status: str, reason: str | None, state: str) -> None:
    respx.get(f"{HR}/li_account/GetAccountStatus/77").respond(
        200,
        json={
            "accountId": 77,
            "status": status,
            "failureReason": reason,
            "profile": {"fullName": "Mia Acme", "profileUrl": "https://www.linkedin.com/in/mia"},
        },
    )
    login = await HeyReachClient("k").account_status("77")
    assert (login.state, login.reason, login.name) == (state, reason, "Mia Acme")


@respx.mock
async def test_heyreach_pin_and_campaign_accounts() -> None:
    pin = respx.post(f"{HR}/li_account/SubmitPin").respond(200)
    await HeyReachClient("k").submit_pin("77", "123456")
    assert json.loads(pin.calls.last.request.content) == {"accountId": 77, "pin": "123456"}

    add = respx.post(f"{HR}/campaign/AddLinkedInAccountsToCampaign").respond(
        200,
        json={
            "linkedInAccountAdditionResults": [
                {"id": 77, "success": False, "errorStatus": "AccountAlreadyAssignedToThisCampaign"}
            ]
        },
    )
    await HeyReachClient("k").add_accounts_to_campaign("235", ["77"])  # already there: fine
    assert json.loads(add.calls.last.request.content) == {
        "campaignId": 235,
        "linkedInAccountIds": [77],
    }
    add.respond(
        200,
        json={
            "linkedInAccountAdditionResults": [
                {"id": 77, "success": False, "errorStatus": "AccountDisconnected"}
            ]
        },
    )
    with pytest.raises(ProviderError, match="AccountDisconnected"):
        await HeyReachClient("k").add_accounts_to_campaign("235", ["77"])

    remove = respx.delete(f"{HR}/li_account/RemoveAccount/77").respond(200)
    await HeyReachClient("k").remove_account("77")
    assert remove.calls.last.request.url.params["force"] == "true"


@respx.mock
async def test_instantly_inbox_is_created_and_appended_to_the_campaign() -> None:
    from app.providers.base import InboxSetup

    create = respx.post(f"{IN}/accounts").respond(200, json={"email": "mia@acme.test"})
    await InstantlyClient("k").create_account(
        InboxSetup(
            email="mia@acme.test",
            first_name="Mia",
            last_name="Acme",
            provider_code=2,
            password="app pw",
            imap_host="imap.gmail.com",
            imap_port=993,
            smtp_host="smtp.gmail.com",
            smtp_port=587,
        )
    )
    body = json.loads(create.calls.last.request.content)
    assert body["provider_code"] == 2 and body["imap_username"] == "mia@acme.test"
    assert body["imap_password"] == body["smtp_password"] == "app pw"

    respx.get(f"{IN}/campaigns/c-1").respond(200, json={"id": "c-1", "email_list": ["a@x.test"]})
    patch = respx.patch(f"{IN}/campaigns/c-1").respond(200, json={})
    await InstantlyClient("k").add_account_to_campaign("c-1", "mia@acme.test")
    assert json.loads(patch.calls.last.request.content) == {
        "email_list": ["a@x.test", "mia@acme.test"]
    }
    await InstantlyClient("k").add_account_to_campaign("c-1", "A@x.test")  # already there
    assert patch.call_count == 1

    delete = respx.delete(f"{IN}/accounts/mia%40acme.test").respond(200, json={})
    await InstantlyClient("k").delete_account("mia@acme.test")
    assert delete.called
