"""A client's own key (§9): a platform admin gives one client its own provider key
(e.g. its own HeyReach or Instantly workspace). It replaces the platform key for that
client only; removing it goes back to the platform key."""

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import AuditLog
from app.providers.base import ExternalCampaign
from tests.integration.conftest import FakeProviders, SeededTenant, save_platform_key


def _url(t: SeededTenant, provider: str) -> str:
    return f"/api/v1/admin/clients/{t.client.id}/keys/{provider}"


async def _owners(api: AsyncClient, platform: SeededTenant, t: SeededTenant) -> dict[str, Any]:
    resp = await api.get(
        f"/api/v1/admin/clients/{t.client.id}/sending", headers=platform.admin_headers
    )
    assert resp.status_code == 200, resp.text
    return {k["provider"]: k["owner"] for k in resp.json()["keys"]}


async def _mapped(api: AsyncClient, platform: SeededTenant, t: SeededTenant) -> list[str]:
    resp = await api.get(
        f"/api/v1/admin/clients/{t.client.id}/sending", headers=platform.admin_headers
    )
    return [m["channel"] for m in resp.json()["mappings"]["mappings"]]


async def _map_both(
    api: AsyncClient, platform: SeededTenant, t: SeededTenant, providers: FakeProviders
) -> None:
    # The fakes stand in for both workspaces (platform's and client's).
    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="Founders", account_ids=["1"])]
    providers.instantly.campaigns = [ExternalCampaign(id="uuid-1", name="Cold email")]
    resp = await api.put(
        f"/api/v1/admin/clients/{t.client.id}/campaign-mappings",
        json={
            "mappings": [
                {"channel": "linkedin", "external_campaign_id": "235"},
                {"channel": "email", "external_campaign_id": "uuid-1"},
            ]
        },
        headers=platform.admin_headers,
    )
    assert resp.status_code == 200, resp.text


async def test_only_platform_admins_set_client_keys(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    for h in (tenant_a.admin_headers, tenant_a.member_headers):
        put = await api.put(_url(tenant_a, "heyreach"), json={"api_key": "hr-good-key"}, headers=h)
        assert put.status_code == 403
        assert (await api.delete(_url(tenant_a, "heyreach"), headers=h)).status_code == 403
    assert providers.heyreach.calls == []


async def test_slack_is_not_a_client_key(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant
) -> None:
    resp = await api.put(
        _url(tenant_a, "slack"),
        json={"api_key": "https://hooks.slack.com/services/x"},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 422 and "set by the client" in resp.json()["detail"]


async def test_bad_client_key_is_rejected_and_not_saved(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    resp = await api.put(
        _url(tenant_a, "apollo"), json={"api_key": "ap-bad-key"}, headers=platform.admin_headers
    )
    assert resp.status_code in (400, 422), resp.text
    assert (await _owners(api, platform, tenant_a))["apollo"] == "platform"


async def test_client_key_wins_for_that_client_only(
    api: AsyncClient,
    platform: SeededTenant,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    providers: FakeProviders,
) -> None:
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    resp = await api.put(
        _url(tenant_a, "apollo"), json={"api_key": "ap-good-key"}, headers=platform.admin_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["owner"] == "client" and body["status"] == "active"
    assert body["webhook_secret"] is None and body["webhook_url"] is None
    assert body["campaign_cleared"] is False
    assert "ap-good-key" not in resp.text

    assert (await _owners(api, platform, tenant_a))["apollo"] == "client"
    assert (await _owners(api, platform, tenant_b))["apollo"] == "platform"


async def test_new_workspace_clears_its_channel_campaign_and_issues_a_webhook_secret(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    await save_platform_key(api, platform, "instantly", "in-good-key")
    await _map_both(api, platform, tenant_a, providers)

    resp = await api.put(
        _url(tenant_a, "heyreach"), json={"api_key": "hr-good-key"}, headers=platform.admin_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["campaign_cleared"] is True
    assert body["webhook_secret"]  # shown once
    assert body["webhook_url"].endswith(f"/webhooks/heyreach/{tenant_a.client.id}")
    # Only LinkedIn's campaign was in the HeyReach workspace.
    assert await _mapped(api, platform, tenant_a) == ["email"]

    # Saving the same client's key again (a new key, same workspace) keeps the campaign
    # and does not issue another secret.
    await _map_both(api, platform, tenant_a, providers)
    again = await api.put(
        _url(tenant_a, "heyreach"), json={"api_key": "hr-good-key"}, headers=platform.admin_headers
    )
    assert again.json()["campaign_cleared"] is False and again.json()["webhook_secret"] is None
    assert sorted(await _mapped(api, platform, tenant_a)) == ["email", "linkedin"]


async def test_removing_goes_back_to_the_platform_key(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    await save_platform_key(api, platform, "instantly", "in-good-key")
    missing = await api.delete(_url(tenant_a, "instantly"), headers=platform.admin_headers)
    assert missing.status_code == 404

    await api.put(
        _url(tenant_a, "instantly"), json={"api_key": "in-good-key"}, headers=platform.admin_headers
    )
    await _map_both(api, platform, tenant_a, providers)
    resp = await api.delete(_url(tenant_a, "instantly"), headers=platform.admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"campaign_cleared": True}
    assert (await _owners(api, platform, tenant_a))["instantly"] == "platform"
    assert await _mapped(api, platform, tenant_a) == ["linkedin"]

    async with system_session() as db:
        actions = list(
            await db.scalars(
                select(AuditLog.action).where(AuditLog.client_id == tenant_a.client.id)
            )
        )
    assert "integration.saved" in actions and "integration.removed" in actions
