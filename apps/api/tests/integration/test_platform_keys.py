"""Platform keys (§9): one key per provider, set by a platform admin, used by every
client without its own; clients never see or set them; campaigns of the shared
workspace are set up per client by a platform admin."""

import json
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.core.crypto import CryptoError, decrypt_secret
from app.core.db import system_session
from app.models import Integration, PlatformCredential
from app.models.enums import IntegrationProvider, IntegrationStatus
from app.orchestrator.push import push_client
from app.providers.base import ExternalCampaign
from app.providers.factory import encrypt_api_key, key_context, platform_key_context
from app.services.sourcing import run_sourcing
from app.tasks.scheduled import clients_to_source, clients_with_unsent_leads
from tests.integration.conftest import FakeProviders, SeededTenant, save_platform_key
from tests.integration.test_push_export import NOW, approved_lead
from tests.integration.test_sourcing_validation import PROFILE, person

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


async def _platform_row(provider: IntegrationProvider) -> PlatformCredential:
    async with system_session() as db:
        row = await db.scalar(
            select(PlatformCredential).where(PlatformCredential.provider == provider)
        )
    assert row is not None
    return row


async def _map_linkedin(api: AsyncClient, platform: SeededTenant, t: SeededTenant) -> Any:
    return await api.put(
        f"/api/v1/admin/clients/{t.client.id}/campaign-mappings",
        json={"mappings": [{"channel": "linkedin", "external_campaign_id": "235"}]},
        headers=platform.admin_headers,
    )


# ---------------------------------------------------------------- who may do what


async def test_only_platform_admins_see_or_set_platform_keys(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    for h in (tenant_a.admin_headers, tenant_a.member_headers):
        assert (await api.get("/api/v1/admin/platform-keys", headers=h)).status_code == 403
        put = await api.put(
            "/api/v1/admin/platform-keys/apollo", json={"api_key": "ap-good-key"}, headers=h
        )
        assert put.status_code == 403
    assert providers.apollo.calls == []


async def test_client_admins_cannot_set_managed_providers(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    for provider, key in (("apollo", "ap-good-key"), ("heyreach", "hr-good-key")):
        resp = await api.put(
            f"/api/v1/integrations/{provider}",
            json={"api_key": key},
            headers=tenant_a.admin_headers,
        )
        assert resp.status_code == 403 and "managed by LeadPilot" in resp.json()["detail"]
    assert providers.apollo.calls == [] and providers.heyreach.calls == []


# ---------------------------------------------------------------- saving


async def test_platform_key_is_checked_encrypted_and_never_returned(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    bad = await api.put(
        "/api/v1/admin/platform-keys/heyreach",
        json={"api_key": "wrong-key-1"},
        headers=platform.admin_headers,
    )
    assert bad.status_code == 422
    async with system_session() as db:
        assert (await db.scalars(select(PlatformCredential))).all() == []

    body = await save_platform_key(api, platform, "heyreach", "hr-good-key")
    assert body["status"] == "active" and body["sends_webhooks"]
    secret = body["webhook_secret"]
    assert secret and "hr-good-key" not in json.dumps(body)

    row = await _platform_row(IntegrationProvider.HEYREACH)
    context = platform_key_context(IntegrationProvider.HEYREACH)
    assert decrypt_secret(row.api_key_encrypted, context) == "hr-good-key"
    # Bound to the platform: it does not decrypt as any client's key.
    try:
        decrypt_secret(
            row.api_key_encrypted, key_context(platform.client.id, IntegrationProvider.HEYREACH)
        )
        raise AssertionError("decrypted with a client context")
    except CryptoError:
        pass

    # Saving again keeps the webhook secret and does not show it again.
    again = await save_platform_key(api, platform, "heyreach", "hr-good-key")
    assert again["webhook_secret"] is None and again["has_webhook_secret"]
    # Apollo sends no webhooks: no secret.
    apollo = await save_platform_key(api, platform, "apollo", "ap-good-key")
    assert apollo["webhook_secret"] is None and not apollo["sends_webhooks"]

    listed = await api.get("/api/v1/admin/platform-keys", headers=platform.admin_headers)
    assert {k["provider"]: k["status"] for k in listed.json()} == {
        "apollo": "active",
        "verifier": None,
        "heyreach": "active",
        "instantly": None,
        "monid": None,
        "vayne": None,
        "loopster": None,
    }
    assert "good-key" not in listed.text

    # Slack is the client's own channel, never a platform key.
    slack = await api.put(
        "/api/v1/admin/platform-keys/slack",
        json={"api_key": "https://hooks.slack.com/x"},
        headers=platform.admin_headers,
    )
    assert slack.status_code == 422


async def test_clients_see_managed_providers_without_keys_or_webhooks(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    await save_platform_key(api, platform, "verifier", "mv-good-key")
    listed = await api.get("/api/v1/integrations", headers=tenant_a.member_headers)
    assert [(i["provider"], i["owner"], i["status"], i["webhook_url"]) for i in listed.json()] == [
        ("heyreach", "platform", "active", None),
        ("verifier", "platform", "active", None),
    ]
    setup = (await api.get("/api/v1/client", headers=tenant_a.admin_headers)).json()["setup"]
    assert setup["integrations"] == {"heyreach": "active", "verifier": "active"}


# ---------------------------------------------------------------- the shared workspace


async def test_shared_workspace_campaigns_are_set_up_by_a_platform_admin(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
) -> None:
    providers.heyreach.campaigns = [
        ExternalCampaign(id="235", name="Acme LinkedIn", account_ids=["1"]),
        ExternalCampaign(id="236", name="Globex LinkedIn", account_ids=["2"]),
    ]
    await save_platform_key(api, platform, "heyreach", "hr-good-key")

    # The workspace holds every client's campaigns: a client never lists them or maps one.
    h = tenant_a.admin_headers
    listed = await api.get("/api/v1/integrations/heyreach/campaigns", headers=h)
    assert listed.status_code == 403
    mapped = await api.put(
        "/api/v1/campaign-mappings",
        json={"mappings": [{"channel": "linkedin", "external_campaign_id": "236"}]},
        headers=h,
    )
    assert mapped.status_code == 403
    for path in ("sending", "campaigns/heyreach"):
        url = f"/api/v1/admin/clients/{tenant_b.client.id}/{path}"
        assert (await api.get(url, headers=h)).status_code == 403

    # The platform admin lists and maps for one client.
    url = f"/api/v1/admin/clients/{tenant_a.client.id}/campaigns/heyreach"
    campaigns = await api.get(url, headers=platform.admin_headers)
    assert [c["id"] for c in campaigns.json()] == ["235", "236"]
    assert (await _map_linkedin(api, platform, tenant_a)).status_code == 200

    sending = await api.get(
        f"/api/v1/admin/clients/{tenant_a.client.id}/sending", headers=platform.admin_headers
    )
    body = sending.json()
    assert body["name"] == "Acme"
    keys = {k["provider"]: (k["owner"], k["status"]) for k in body["keys"]}
    assert keys["heyreach"] == ("platform", "active") and keys["apollo"] == (None, None)
    assert body["webhook_urls"]["heyreach"].endswith(f"/webhooks/heyreach/{tenant_a.client.id}")
    assert [m["external_campaign_id"] for m in body["mappings"]["mappings"]] == ["235"]

    # B is untouched; the client sees its own mapping.
    b = await api.get("/api/v1/campaign-mappings", headers=tenant_b.admin_headers)
    assert b.json()["mappings"] == []
    a = await api.get("/api/v1/campaign-mappings", headers=tenant_a.member_headers)
    assert a.json()["mappings"][0]["external_campaign_name"] == "Acme LinkedIn"

    missing = await api.get(
        "/api/v1/admin/clients/00000000-0000-0000-0000-000000000000/sending",
        headers=platform.admin_headers,
    )
    assert missing.status_code == 404


async def test_leads_are_pushed_with_the_platform_key(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="Acme", account_ids=["77"])]
    await approved_lead(tenant_a, email=False)
    assert await clients_with_unsent_leads() == []  # no sending key anywhere yet

    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    await _map_linkedin(api, platform, tenant_a)
    assert await clients_with_unsent_leads() == [tenant_a.client.id]
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.pushed == {"linkedin": 1}
    [(campaign, account, _)] = providers.heyreach.pushes
    assert (campaign, account) == ("235", "77")


async def test_a_rejected_platform_key_pauses_every_client(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    await api.put(
        "/api/v1/client/profile",
        json=PROFILE | {"daily_lead_quota": 5},
        headers=tenant_a.admin_headers,
    )
    assert await clients_to_source() == [tenant_a.client.id]

    providers.apollo.people = [person(1)]
    providers.apollo.revoked = True
    run = await run_sourcing(tenant_a.client.id)
    assert run.error and run.created == 0
    assert (await _platform_row(IntegrationProvider.APOLLO)).status == IntegrationStatus.INVALID
    assert (await run_sourcing(tenant_a.client.id)).skipped == "lead search is not set up"
    assert await clients_to_source() == []

    # A new platform key resumes everyone.
    providers.apollo.revoked = False
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    assert (await run_sourcing(tenant_a.client.id)).created == 1


async def test_a_clients_own_key_wins_and_never_falls_back(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
) -> None:
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    for t in (tenant_a, tenant_b):
        await api.put(
            "/api/v1/client/profile",
            json=PROFILE | {"daily_lead_quota": 5},
            headers=t.admin_headers,
        )
    # A has its own Apollo key, now rejected: A waits for it, B runs on the platform key.
    async with system_session() as db:
        db.add(
            Integration(
                client_id=tenant_a.client.id,
                provider=IntegrationProvider.APOLLO,
                api_key_encrypted=encrypt_api_key(
                    tenant_a.client.id, IntegrationProvider.APOLLO, "ap-good-key"
                ),
                status=IntegrationStatus.INVALID,
            )
        )
        await db.commit()
    assert await clients_to_source() == [tenant_b.client.id]
    assert (await run_sourcing(tenant_a.client.id)).skipped == "lead search is not set up"
    listed = await api.get("/api/v1/integrations", headers=tenant_a.admin_headers)
    assert [(i["provider"], i["owner"], i["status"]) for i in listed.json()] == [
        ("apollo", "client", "invalid")
    ]


async def test_webhooks_for_platform_keys_use_the_platform_secret(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    body = json.loads((FIXTURES / "heyreach/webhook_reply.json").read_text(encoding="utf-8"))
    url = f"/webhooks/heyreach/{tenant_a.client.id}"
    # No key anywhere: refused.
    assert (await api.post(url, json=body, headers={"X-Webhook-Secret": "x"})).status_code == 401

    secret = (await save_platform_key(api, platform, "heyreach", "hr-good-key"))["webhook_secret"]
    wrong = await api.post(url, json=body, headers={"X-Webhook-Secret": "not-it"})
    assert wrong.status_code == 401
    ok = await api.post(url, json=body, headers={"X-Webhook-Secret": secret})
    assert ok.status_code in (200, 202), ok.text

    # Rotating issues a new secret; the old one stops working.
    rotated = await api.post(
        "/api/v1/admin/platform-keys/heyreach/webhook-secret", headers=platform.admin_headers
    )
    assert rotated.status_code == 200
    stale = await api.post(url, json=body, headers={"X-Webhook-Secret": secret})
    assert stale.status_code == 401
    fresh = rotated.json()["webhook_secret"]
    assert (await api.post(url, json=body, headers={"X-Webhook-Secret": fresh})).status_code in (
        200,
        202,
    )
