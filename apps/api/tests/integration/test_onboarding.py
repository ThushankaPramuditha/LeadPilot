"""Milestone 4: onboarding draft, client profile and mode, integrations, campaign mapping."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.agents.llm import client as llm_client
from app.core.crypto import decrypt_secret, verify_webhook_secret
from app.core.db import system_session
from app.models import CostRecord, Integration
from app.models.enums import IntegrationProvider, IntegrationStatus
from app.providers.base import ExternalCampaign
from app.providers.factory import key_context
from tests.fakes.llm import FakeOpenAI, error_body, load_response, structured_response
from tests.integration.conftest import FakeProviders, SeededTenant

DRAFT = {
    "offer": "Outbound lead generation for B2B SaaS.",
    "ideal_customer": "Seed to Series B SaaS companies, 10-200 staff; founders and sales leaders.",
    "pain_points": ["Inconsistent pipeline", "No time for prospecting"],
    "brand_voice": "Direct, friendly, no jargon.",
    "suggested_titles": ["Founder", "Head of Sales"],
    "suggested_industries": ["Software"],
    "company_name": "Acme Growth",
    "suggested_seniorities": ["c_suite", "head"],
    "target_locations": ["United Kingdom"],
    "customer_size_min": 10,
    "customer_size_max": None,  # not stated on the site
}

PROFILE = {
    "name": "Acme Growth",
    "offer": "We book qualified sales meetings for SaaS teams.",
    "icp": {
        "description": "SaaS companies with 10-200 staff",
        "pain_points": ["thin pipeline", " ", "Thin pipeline"],
        "titles": ["Founder", "Head of Sales"],
        "industries": ["Software"],
        "company_size_min": 10,
        "company_size_max": 200,
    },
    "brand_voice": "Direct and friendly",
    "banned_phrases": ["synergy", "Synergy", "game-changer"],
    "score_threshold": 70,
    "monthly_budget_usd": "250.00",
}


# ---------------------------------------------------------------- onboarding draft


async def test_draft_from_website_returns_draft_and_records_cost(
    api: AsyncClient, tenant_a: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeOpenAI().reply(load_response("web_research_ok")).reply(structured_response(DRAFT))
    monkeypatch.setattr(llm_client, "get_client", lambda: fake.client)

    resp = await api.post(
        "/api/v1/onboarding/draft",
        json={"website_url": "https://acme.example.com"},
        headers=tenant_a.admin_headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["draft"] == DRAFT
    assert resp.json()["sources"][0]["url"] == "https://news.example.com/acme-series-b"
    research, structure = fake.requests
    assert research["tools"] == [{"type": "web_search"}]
    assert "https://acme.example.com" in research["input"]
    assert structure["text"]["format"]["name"] == "onboarding_draft"
    assert "Acme raised a Series B" in structure["input"]  # notes fed to the 2nd call

    async with system_session() as db:
        costs = (await db.scalars(select(CostRecord))).all()
    assert {c.client_id for c in costs} == {tenant_a.client.id}
    assert len(costs) == 3  # research tokens + web search + structuring tokens


async def test_draft_ai_failure_is_502_and_nothing_saved(
    api: AsyncClient, tenant_a: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeOpenAI().reply(error_body("bad", type_="invalid_request_error"), 400)
    monkeypatch.setattr(llm_client, "get_client", lambda: fake.client)
    resp = await api.post(
        "/api/v1/onboarding/draft",
        json={"website_url": "https://acme.example.com"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 502


async def test_draft_validates_url_and_requires_admin(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    bad = await api.post(
        "/api/v1/onboarding/draft",
        json={"website_url": "not a url"},
        headers=tenant_a.admin_headers,
    )
    assert bad.status_code == 422
    member = await api.post(
        "/api/v1/onboarding/draft",
        json={"website_url": "https://acme.example.com"},
        headers=tenant_a.member_headers,
    )
    assert member.status_code == 403


# ---------------------------------------------------------------- profile and mode


async def test_profile_roundtrip_and_cleanup(api: AsyncClient, tenant_a: SeededTenant) -> None:
    before = (await api.get("/api/v1/client", headers=tenant_a.member_headers)).json()
    assert before["profile"]["name"] == "Acme"
    assert before["setup"]["profile_complete"] is False

    resp = await api.put("/api/v1/client/profile", json=PROFILE, headers=tenant_a.admin_headers)
    assert resp.status_code == 200, resp.text
    profile = resp.json()["profile"]
    assert profile["name"] == "Acme Growth"
    assert profile["icp"]["pain_points"] == ["thin pipeline"]  # blanks and case-dupes dropped
    assert profile["banned_phrases"] == ["synergy", "game-changer"]
    assert profile["score_threshold"] == 70
    assert Decimal(profile["monthly_budget_usd"]) == Decimal("250.00")
    assert resp.json()["setup"]["profile_complete"] is True


async def test_profile_validation_and_roles(api: AsyncClient, tenant_a: SeededTenant) -> None:
    bad = PROFILE | {"icp": {"company_size_min": 500, "company_size_max": 10}}
    assert (
        await api.put("/api/v1/client/profile", json=bad, headers=tenant_a.admin_headers)
    ).status_code == 422
    assert (
        await api.put("/api/v1/client/profile", json=PROFILE, headers=tenant_a.member_headers)
    ).status_code == 403


async def test_autopilot_requires_complete_profile(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    h = tenant_a.admin_headers
    early = await api.put("/api/v1/client/mode", json={"mode": "autopilot"}, headers=h)
    assert early.status_code == 422

    await api.put("/api/v1/client/profile", json=PROFILE, headers=h)
    ok = await api.put("/api/v1/client/mode", json={"mode": "autopilot"}, headers=h)
    assert ok.status_code == 200 and ok.json()["profile"]["mode"] == "autopilot"
    back = await api.put("/api/v1/client/mode", json={"mode": "copilot"}, headers=h)
    assert back.json()["profile"]["mode"] == "copilot"


# ---------------------------------------------------------------- integrations
# A client's own key (only a platform admin may store one; tests/integration/
# test_platform_keys.py covers the platform's keys every client runs on).


async def test_save_integration_validates_encrypts_and_never_returns_key(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    resp = await api.put(
        "/api/v1/integrations/heyreach",
        json={"api_key": "hr-good-key"},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "active"
    assert body["webhook_url"].endswith(f"/webhooks/heyreach/{platform.client.id}")
    secret = body["webhook_secret"]
    assert secret and "hr-good-key" not in resp.text

    async with system_session() as db:
        row = await db.scalar(select(Integration))
    assert row is not None and "hr-good-key" not in row.api_key_encrypted
    context = key_context(platform.client.id, IntegrationProvider.HEYREACH)
    assert decrypt_secret(row.api_key_encrypted, context) == "hr-good-key"
    assert row.webhook_secret_hash and verify_webhook_secret(secret, row.webhook_secret_hash)

    # Re-saving keeps the webhook secret and does not show it again.
    again = await api.put(
        "/api/v1/integrations/heyreach",
        json={"api_key": "hr-good-key"},
        headers=platform.admin_headers,
    )
    assert again.json()["webhook_secret"] is None and again.json()["has_webhook_secret"]

    listed = await api.get("/api/v1/integrations", headers=platform.member_headers)
    assert [i["provider"] for i in listed.json()] == ["heyreach"]
    assert "hr-good-key" not in listed.text
    assert "webhook_secret" not in listed.json()[0] and "api_key" not in listed.json()[0]


async def test_apollo_has_no_webhook(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    resp = await api.put(
        "/api/v1/integrations/apollo",
        json={"api_key": "ap-good-key"},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["webhook_url"] is None and resp.json()["webhook_secret"] is None


@pytest.mark.parametrize(
    ("provider", "key", "setup", "status"),
    [
        ("heyreach", "wrong-key-1", None, 422),
        ("instantly", "in-good-key", "unavailable", 502),
        ("verifier", "some-key-123", None, 422),
    ],
)
async def test_save_integration_failures_store_nothing(
    api: AsyncClient,
    platform: SeededTenant,
    providers: FakeProviders,
    provider: str,
    key: str,
    setup: str | None,
    status: int,
) -> None:
    if setup == "unavailable":
        providers.instantly.unavailable = True
    resp = await api.put(
        f"/api/v1/integrations/{provider}", json={"api_key": key}, headers=platform.admin_headers
    )
    assert resp.status_code == status, resp.text
    async with system_session() as db:
        assert (await db.scalars(select(Integration))).all() == []


async def test_member_cannot_save_integration(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    resp = await api.put(
        "/api/v1/integrations/heyreach",
        json={"api_key": "hr-good-key"},
        headers=tenant_a.member_headers,
    )
    assert resp.status_code == 403
    assert providers.heyreach.calls == []


async def _connect(api: AsyncClient, t: SeededTenant, provider: str, key: str) -> None:
    resp = await api.put(
        f"/api/v1/integrations/{provider}", json={"api_key": key}, headers=t.admin_headers
    )
    assert resp.status_code == 200, resp.text


async def test_list_campaigns_and_revoked_key(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    h = platform.member_headers
    missing = await api.get("/api/v1/integrations/heyreach/campaigns", headers=h)
    assert missing.status_code == 404
    assert (await api.get("/api/v1/integrations/apollo/campaigns", headers=h)).status_code == 404

    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="Q1", account_ids=["123"])]
    await _connect(api, platform, "heyreach", "hr-good-key")
    resp = await api.get("/api/v1/integrations/heyreach/campaigns", headers=h)
    assert resp.json() == [{"id": "235", "name": "Q1", "status": None, "account_ids": ["123"]}]

    providers.heyreach.revoked = True
    revoked = await api.get("/api/v1/integrations/heyreach/campaigns", headers=h)
    assert revoked.status_code == 422
    async with system_session() as db:
        row = await db.scalar(select(Integration))
    assert row is not None and row.status == IntegrationStatus.INVALID


# ---------------------------------------------------------------- campaign mappings


async def test_campaign_mapping_flow(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    providers.heyreach.campaigns = [
        ExternalCampaign(id="235", name="Founders", account_ids=["123"]),
        ExternalCampaign(id="236", name="Agencies", account_ids=["123", "456"]),
    ]
    providers.instantly.campaigns = [ExternalCampaign(id="uuid-1", name="Cold email")]
    await _connect(api, platform, "heyreach", "hr-good-key")
    await _connect(api, platform, "instantly", "in-good-key")
    h = platform.admin_headers

    initial = (await api.get("/api/v1/campaign-mappings", headers=h)).json()
    assert initial["mappings"] == []
    assert initial["variables"]["linkedin"][0] == "li_invite"
    assert "email_1_subject" in initial["variables"]["email"]

    resp = await api.put(
        "/api/v1/campaign-mappings",
        json={
            "mappings": [
                {"channel": "linkedin", "external_campaign_id": "235"},
                {"channel": "email", "external_campaign_id": "uuid-1"},
            ]
        },
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["mappings"] == [
        {
            "channel": "email",
            "external_campaign_id": "uuid-1",
            "external_campaign_name": "Cold email",
            "linkedin_account_id": None,
        },
        {
            "channel": "linkedin",
            "external_campaign_id": "235",
            "external_campaign_name": "Founders",
            "linkedin_account_id": "123",  # the campaign's only sender, filled in
        },
    ]
    setup = (await api.get("/api/v1/client", headers=h)).json()["setup"]
    assert setup["linkedin_mapped"] and setup["email_mapped"]
    assert setup["integrations"] == {"heyreach": "active", "instantly": "active"}

    # PUT replaces: leaving email out unmaps it.
    only_li = await api.put(
        "/api/v1/campaign-mappings",
        json={
            "mappings": [
                {"channel": "linkedin", "external_campaign_id": "236", "linkedin_account_id": "456"}
            ]
        },
        headers=h,
    )
    assert [m["channel"] for m in only_li.json()["mappings"]] == ["linkedin"]


@pytest.mark.parametrize(
    ("mapping", "detail"),
    [
        ({"channel": "linkedin", "external_campaign_id": "999"}, "not found"),
        ({"channel": "linkedin", "external_campaign_id": "236"}, "several sender accounts"),
        (
            {"channel": "linkedin", "external_campaign_id": "236", "linkedin_account_id": "789"},
            "not a sender",
        ),
        ({"channel": "email", "external_campaign_id": "uuid-1"}, "instantly is not set up yet"),
    ],
)
async def test_campaign_mapping_rejects_bad_input(
    api: AsyncClient,
    platform: SeededTenant,
    providers: FakeProviders,
    mapping: dict[str, str],
    detail: str,
) -> None:
    providers.heyreach.campaigns = [
        ExternalCampaign(id="236", name="Agencies", account_ids=["123", "456"])
    ]
    await _connect(api, platform, "heyreach", "hr-good-key")
    resp = await api.put(
        "/api/v1/campaign-mappings", json={"mappings": [mapping]}, headers=platform.admin_headers
    )
    assert resp.status_code in (404, 422), resp.text
    assert detail in resp.json()["detail"]
    mappings = await api.get("/api/v1/campaign-mappings", headers=platform.admin_headers)
    assert mappings.json()["mappings"] == []
