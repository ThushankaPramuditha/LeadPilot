"""SEC-01: client A can never read or change client B's data.

Two layers are tested separately:
- API layer: every /api/v1 route needs auth, and tenant-scoped routes only see the
  caller's client.
- Database layer: PostgreSQL row-level security blocks cross-tenant rows even for
  queries that forget the ``client_id`` filter.

When adding a router, add its cross-tenant read and write cases here.
"""

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from app.core.db import get_sessionmaker, system_session, tenant_session
from app.core.tenancy import TenantContext
from app.models import (
    CampaignMapping,
    Client,
    CostRecord,
    Integration,
    Lead,
    LeadStatusHistory,
    MessageSet,
    Reply,
    ResearchBriefRecord,
    SourceCursor,
    Suppression,
    User,
    WebhookEvent,
)
from app.models.enums import (
    Channel,
    CostKind,
    IntegrationProvider,
    IntegrationStatus,
    LeadSourceKind,
    SuppressionReason,
    UserRole,
)
from app.providers.base import ExternalCampaign
from app.providers.factory import encrypt_api_key
from tests.integration.conftest import FakeProviders, SeededTenant
from tests.jwt_helpers import make_token


def _ctx(t: SeededTenant) -> TenantContext:
    return TenantContext(client_id=t.client.id, user_id=t.admin.id, role=t.admin.role)


# ---------------------------------------------------------------- authentication


async def test_every_api_route_requires_auth(api: AsyncClient) -> None:
    schema = (await api.get("/openapi.json")).json()
    routes = [
        (method, re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path))
        for path, ops in schema["paths"].items()
        if path.startswith("/api/v1")
        for method in ops
    ]
    assert routes, "no /api/v1 routes found"
    for method, path in routes:
        resp = await api.request(method.upper(), path, json={})
        assert resp.status_code == 401, f"{method.upper()} {path} -> {resp.status_code}"


async def test_invalid_and_expired_tokens_rejected(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    sub = str(tenant_a.admin.id)
    for token in [
        "not-a-jwt",
        make_token(sub, ttl=-10),
        make_token(sub, audience="other"),
        make_token("not-a-user-id"),
    ]:
        resp = await api.get("/api/v1/users", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


async def test_valid_token_without_account_is_forbidden(api: AsyncClient) -> None:
    headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()))}"}
    assert (await api.get("/api/v1/users", headers=headers)).status_code == 403


# ---------------------------------------------------------------- API layer: /users


async def test_list_users_only_shows_own_tenant(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    resp = await api.get("/api/v1/users", headers=tenant_a.admin_headers)
    assert resp.status_code == 200
    emails = {u["email"] for u in resp.json()}
    assert emails == {tenant_a.admin.email, tenant_a.member.email}


async def test_cannot_update_other_tenants_user(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    resp = await api.patch(
        f"/api/v1/users/{tenant_b.member.id}",
        json={"role": "client_admin"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 404  # never reveal that the row exists

    async with system_session() as session:
        target = await session.get(User, tenant_b.member.id)
        assert target is not None and target.role == UserRole.CLIENT_USER


async def test_admin_can_update_own_tenants_user(api: AsyncClient, tenant_a: SeededTenant) -> None:
    resp = await api.patch(
        f"/api/v1/users/{tenant_a.member.id}",
        json={"role": "client_admin"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "client_admin"


async def test_member_cannot_change_roles(api: AsyncClient, tenant_a: SeededTenant) -> None:
    resp = await api.patch(
        f"/api/v1/users/{tenant_a.admin.id}",
        json={"role": "client_user"},
        headers=tenant_a.member_headers,
    )
    assert resp.status_code == 403


async def test_client_admin_cannot_grant_platform_admin(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    resp = await api.patch(
        f"/api/v1/users/{tenant_a.member.id}",
        json={"role": "platform_admin"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------- database layer: RLS


async def test_rls_hides_other_tenants_rows_without_filter(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with tenant_session(_ctx(tenant_a)) as session:
        users = (await session.scalars(select(User))).all()  # deliberately unfiltered
        clients = (await session.scalars(select(Client))).all()
    assert {u.client_id for u in users} == {tenant_a.client.id}
    assert [c.id for c in clients] == [tenant_a.client.id]


async def test_rls_survives_commit_within_session(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with tenant_session(_ctx(tenant_a)) as session:
        await session.commit()  # new transaction must re-apply the tenant setting
        count = await session.scalar(select(func.count()).select_from(User))
    assert count == 2


async def test_rls_blocks_writes_into_other_tenant(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with tenant_session(_ctx(tenant_a)) as session:
        session.add(
            Integration(
                client_id=tenant_b.client.id,
                provider=IntegrationProvider.APOLLO,
                api_key_encrypted="x",
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.commit()


async def test_rls_blocks_updates_to_other_tenant(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with tenant_session(_ctx(tenant_a)) as session:
        hidden = await session.get(User, tenant_b.member.id)
    assert hidden is None


async def test_session_without_tenant_sees_nothing(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with get_sessionmaker()() as session:  # no tenant, no bypass
        assert await session.scalar(select(func.count()).select_from(User)) == 0
        assert await session.scalar(select(func.count()).select_from(Client)) == 0


# ---------------------------------------------------------------- leads, uploads, suppressions

_CSV = b"email,first_name\nsame@shared.com,Pat\n"


async def _upload(api: AsyncClient, t: SeededTenant) -> None:
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("l.csv", _CSV, "text/csv")},
        headers=t.admin_headers,
    )
    assert resp.status_code == 200 and resp.json()["created"] == 1


async def test_leads_list_and_detail_are_tenant_scoped(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    await _upload(api, tenant_a)
    await _upload(api, tenant_b)
    a_items = (await api.get("/api/v1/leads", headers=tenant_a.admin_headers)).json()["items"]
    b_items = (await api.get("/api/v1/leads", headers=tenant_b.admin_headers)).json()["items"]
    assert len(a_items) == len(b_items) == 1
    assert a_items[0]["id"] != b_items[0]["id"]

    resp = await api.get(f"/api/v1/leads/{b_items[0]['id']}", headers=tenant_a.admin_headers)
    assert resp.status_code == 404


async def test_rls_suppressions_global_readable_but_not_writable(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with system_session() as session:
        session.add_all(
            [
                Suppression(
                    client_id=None, email="g@x.com", reason=SuppressionReason.DO_NOT_CONTACT
                ),
                Suppression(
                    client_id=tenant_b.client.id, email="b@x.com", reason=SuppressionReason.CUSTOMER
                ),
            ]
        )
        await session.commit()

    async with tenant_session(_ctx(tenant_a)) as session:
        visible = {s.email for s in (await session.scalars(select(Suppression))).all()}
        assert visible == {"g@x.com"}  # global yes, tenant B no

        session.add(
            Suppression(client_id=None, email="new@x.com", reason=SuppressionReason.DO_NOT_CONTACT)
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.commit()


async def test_rls_lead_tables_hide_other_tenant(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    await _upload(api, tenant_b)
    async with tenant_session(_ctx(tenant_a)) as session:
        assert (await session.scalars(select(Lead))).all() == []
        assert (await session.scalars(select(LeadStatusHistory))).all() == []


# ---------------------------------------------------------------- client, integrations, mappings


async def test_client_profile_is_tenant_scoped(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    body = {"name": "Renamed by A", "offer": "x"}
    resp = await api.put("/api/v1/client/profile", json=body, headers=tenant_a.admin_headers)
    assert resp.status_code == 200
    assert resp.json()["profile"]["id"] == str(tenant_a.client.id)

    b_view = (await api.get("/api/v1/client", headers=tenant_b.admin_headers)).json()
    assert b_view["profile"]["name"] == "Globex"


async def test_integrations_and_mappings_are_tenant_scoped(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant, providers: FakeProviders
) -> None:
    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="B's", account_ids=["9"])]
    # Only B has its own HeyReach key and a mapped campaign.
    async with system_session() as db:
        db.add(
            Integration(
                client_id=tenant_b.client.id,
                provider=IntegrationProvider.HEYREACH,
                api_key_encrypted=encrypt_api_key(
                    tenant_b.client.id, IntegrationProvider.HEYREACH, "hr-good-key"
                ),
                status=IntegrationStatus.ACTIVE,
            )
        )
        db.add(
            CampaignMapping(
                client_id=tenant_b.client.id,
                channel=Channel.LINKEDIN,
                external_campaign_id="235",
                external_campaign_name="B's",
                linkedin_account_id="9",
            )
        )
        await db.commit()
    b_campaigns = await api.get(
        "/api/v1/integrations/heyreach/campaigns", headers=tenant_b.admin_headers
    )
    assert b_campaigns.status_code == 200

    h = tenant_a.admin_headers
    assert (await api.get("/api/v1/integrations", headers=h)).json() == []
    assert (await api.get("/api/v1/campaign-mappings", headers=h)).json()["mappings"] == []
    # A cannot use B's saved key to list campaigns.
    assert (await api.get("/api/v1/integrations/heyreach/campaigns", headers=h)).status_code == 404
    setup = (await api.get("/api/v1/client", headers=h)).json()["setup"]
    assert setup["integrations"] == {} and not setup["linkedin_mapped"]


async def test_rls_hides_research_briefs_and_messages(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with system_session() as session:
        lead = Lead(client_id=tenant_b.client.id, email="x@b.example", source=LeadSourceKind.CSV)
        session.add(lead)
        await session.flush()
        session.add(ResearchBriefRecord(client_id=tenant_b.client.id, lead_id=lead.id, brief={}))
        session.add(
            MessageSet(
                client_id=tenant_b.client.id,
                lead_id=lead.id,
                version=1,
                variables={},
                created_by="system:writing",
            )
        )
        await session.commit()
    async with tenant_session(_ctx(tenant_a)) as session:
        assert (await session.scalars(select(MessageSet))).all() == []
        assert (await session.scalars(select(ResearchBriefRecord))).all() == []
        session.add(ResearchBriefRecord(client_id=tenant_b.client.id, lead_id=lead.id, brief={}))
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.commit()


async def test_rls_hides_new_tables(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with system_session() as session:
        session.add_all(
            [
                CampaignMapping(
                    client_id=tenant_b.client.id,
                    channel=Channel.EMAIL,
                    external_campaign_id="b-campaign",
                ),
                CostRecord(
                    client_id=tenant_b.client.id,
                    kind=CostKind.LLM_TOKENS,
                    quantity=10,
                    cost_usd=Decimal("0.01"),
                ),
                SourceCursor(
                    client_id=tenant_b.client.id,
                    source=LeadSourceKind.APOLLO,
                    query_hash="b",
                    next_page=3,
                ),
            ]
        )
        await session.commit()

    async with tenant_session(_ctx(tenant_a)) as session:
        assert (await session.scalars(select(CampaignMapping))).all() == []
        assert (await session.scalars(select(CostRecord))).all() == []
        assert (await session.scalars(select(SourceCursor))).all() == []
        session.add(
            CampaignMapping(
                client_id=tenant_b.client.id, channel=Channel.LINKEDIN, external_campaign_id="x"
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.commit()


async def test_rls_hides_webhook_events_and_replies(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with system_session() as session:
        lead = Lead(client_id=tenant_b.client.id, email="r@b.example", source=LeadSourceKind.CSV)
        session.add(lead)
        await session.flush()
        event = WebhookEvent(
            client_id=tenant_b.client.id,
            provider=IntegrationProvider.INSTANTLY,
            event_type="reply_received",
            kind="reply",
            dedupe_key="b-event",
            payload={},
        )
        session.add(event)
        await session.flush()
        session.add(
            Reply(
                client_id=tenant_b.client.id,
                lead_id=lead.id,
                webhook_event_id=event.id,
                channel=Channel.EMAIL,
                text="hi",
                received_at=datetime.now(UTC),
            )
        )
        await session.commit()
    async with tenant_session(_ctx(tenant_a)) as session:
        assert (await session.scalars(select(WebhookEvent))).all() == []
        assert (await session.scalars(select(Reply))).all() == []
        session.add(
            WebhookEvent(
                client_id=tenant_b.client.id,
                provider=IntegrationProvider.INSTANTLY,
                event_type="x",
                kind="other",
                dedupe_key="forged",
                payload={},
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.commit()
