"""Plans: the packages clients buy. A platform admin edits them; a client chooses one
(it applies at once: no payment step yet), or a platform admin puts it on one. The
plan's limits then bind the client (quota, budget, AI models, monthly leads, channels,
seats) and the client cannot change them."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import AuditLog, Client
from app.models.enums import Channel
from app.services.plans import seats_left
from app.services.sending import channel_setups
from app.services.sourcing import run_sourcing
from tests.integration.conftest import FakeProviders, SeededTenant
from tests.integration.test_sourcing_validation import PROFILE, connect, leads_of, person

PLAN: dict[str, Any] = {
    "key": "starter",
    "name": "Starter",
    "description": "For a first campaign",
    "price_usd_month": "299.00",
    "leads_per_month": 4,
    "daily_lead_quota": 3,
    "monthly_budget_usd": "50.00",
    "channels": ["linkedin"],
    "linkedin_accounts": 1,
    "inboxes": 0,
    "seats": 2,
    "ai_models": {"research": "gpt-5.4-mini", "writing": "gpt-5.4"},
}


async def _create(api: AsyncClient, platform: SeededTenant, **over: Any) -> dict[str, Any]:
    resp = await api.post("/api/v1/admin/plans", json=PLAN | over, headers=platform.admin_headers)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _assign(
    api: AsyncClient, platform: SeededTenant, t: SeededTenant, plan_id: str | None
) -> Any:
    return await api.put(
        f"/api/v1/admin/clients/{t.client.id}/plan",
        json={"plan_id": plan_id},
        headers=platform.admin_headers,
    )


async def _client(t: SeededTenant) -> Client:
    async with system_session() as db:
        client = await db.get(Client, t.client.id)
    assert client is not None
    return client


# ---------------------------------------------------------------- who may do what


async def test_only_platform_admins_manage_plans(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    plan = await _create(api, platform)
    for h in (tenant_a.admin_headers, tenant_a.member_headers):
        assert (await api.get("/api/v1/admin/plans", headers=h)).status_code == 403
        post = await api.post("/api/v1/admin/plans", json=PLAN | {"key": "x2"}, headers=h)
        assert post.status_code == 403
        put = await api.put(f"/api/v1/admin/plans/{plan['id']}", json=PLAN, headers=h)
        assert put.status_code == 403
        assign = await api.put(
            f"/api/v1/admin/clients/{tenant_a.client.id}/plan",
            json={"plan_id": plan["id"]},
            headers=h,
        )
        assert assign.status_code == 403
    assert (await _client(tenant_a)).plan_id is None


async def test_plans_are_validated(api: AsyncClient, platform: SeededTenant) -> None:
    h = platform.admin_headers
    await _create(api, platform)
    bad = [
        {"key": "Bad Key"},
        {"channels": ["fax"]},
        {"ai_models": {"research": "gpt-9"}},
        {"ai_models": {"dreaming": "gpt-5.4"}},
        {"daily_lead_quota": 10, "leads_per_month": 5},
    ]
    for over in bad:
        resp = await api.post("/api/v1/admin/plans", json=PLAN | over, headers=h)
        assert resp.status_code == 422, over
    dup = await api.post("/api/v1/admin/plans", json=PLAN, headers=h)
    assert dup.status_code == 409


# ---------------------------------------------------------------- assigning


async def test_assigning_a_plan_copies_its_limits_and_editing_it_follows(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    plan = await _create(api, platform)
    resp = await _assign(api, platform, tenant_a, plan["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan"]["key"] == "starter"

    client = await _client(tenant_a)
    assert client.plan_id is not None and str(client.plan_id) == plan["id"]
    assert client.daily_lead_quota == 3
    assert client.monthly_budget_usd == Decimal("50.00")
    assert client.ai_models == {"research": "gpt-5.4-mini", "writing": "gpt-5.4"}

    edited = await api.put(
        f"/api/v1/admin/plans/{plan['id']}",
        json=PLAN | {"daily_lead_quota": 2, "monthly_budget_usd": "80.00", "ai_models": {}},
        headers=platform.admin_headers,
    )
    assert edited.status_code == 200 and edited.json()["clients"] == 1
    client = await _client(tenant_a)
    assert (client.daily_lead_quota, client.monthly_budget_usd) == (2, Decimal("80.00"))
    assert client.ai_models == {}

    listed = (await api.get("/api/v1/admin/plans", headers=platform.admin_headers)).json()
    assert [(p["key"], p["clients"]) for p in listed] == [("starter", 1)]

    # Taking the client off its plan keeps the limits, which can then be set by hand.
    assert (await _assign(api, platform, tenant_a, None)).json()["plan"] is None
    client = await _client(tenant_a)
    assert client.plan_id is None and client.daily_lead_quota == 2

    async with system_session() as db:
        actions = (
            await db.scalars(
                select(AuditLog.action).where(AuditLog.client_id == tenant_a.client.id)
            )
        ).all()
    assert actions.count("client.plan_changed") == 2


async def test_an_inactive_plan_cannot_be_given_to_new_clients(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant, platform: SeededTenant
) -> None:
    plan = await _create(api, platform)
    assert (await _assign(api, platform, tenant_a, plan["id"])).status_code == 200
    await api.put(
        f"/api/v1/admin/plans/{plan['id']}",
        json=PLAN | {"active": False},
        headers=platform.admin_headers,
    )
    assert (await _assign(api, platform, tenant_b, plan["id"])).status_code == 422
    assert (await _assign(api, platform, tenant_a, plan["id"])).status_code == 200  # kept


async def test_a_client_admin_chooses_a_plan_from_those_offered(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    starter = await _create(api, platform)
    old = await _create(api, platform, key="legacy", name="Legacy", active=False)
    h = tenant_a.admin_headers

    offered = (await api.get("/api/v1/client/plans", headers=tenant_a.member_headers)).json()
    assert [p["key"] for p in offered] == ["starter"]  # not the one no longer offered

    member = await api.put(
        "/api/v1/client/plan", json={"plan_id": starter["id"]}, headers=tenant_a.member_headers
    )
    assert member.status_code == 403
    gone = await api.put("/api/v1/client/plan", json={"plan_id": old["id"]}, headers=h)
    assert gone.status_code == 422
    # A client cannot take itself off a plan (only LeadPilot can).
    assert (
        await api.put("/api/v1/client/plan", json={"plan_id": None}, headers=h)
    ).status_code == 422

    chosen = await api.put("/api/v1/client/plan", json={"plan_id": starter["id"]}, headers=h)
    assert chosen.status_code == 200 and chosen.json()["plan"]["key"] == "starter"
    client = await _client(tenant_a)
    assert (client.daily_lead_quota, client.monthly_budget_usd) == (3, Decimal("50.00"))


async def test_a_client_cannot_choose_a_plan_with_fewer_seats_than_its_users(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    solo = await _create(api, platform, key="solo", name="Solo", seats=1)
    resp = await api.put(
        "/api/v1/client/plan", json={"plan_id": solo["id"]}, headers=tenant_a.admin_headers
    )
    assert resp.status_code == 422 and "2 users" in resp.json()["detail"]
    assert (await _client(tenant_a)).plan_id is None
    # A platform admin can still put the client on it (an override).
    assert (await _assign(api, platform, tenant_a, solo["id"])).status_code == 200


# ---------------------------------------------------------------- what a plan locks


async def test_on_a_plan_the_client_cannot_change_quota_budget_or_models(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    plan = await _create(api, platform)
    await _assign(api, platform, tenant_a, plan["id"])
    h = tenant_a.admin_headers

    profile = PROFILE | {"daily_lead_quota": 500, "monthly_budget_usd": 9999}
    assert (await api.put("/api/v1/client/profile", json=profile, headers=h)).status_code == 200
    client = await _client(tenant_a)
    assert (client.daily_lead_quota, client.monthly_budget_usd) == (3, Decimal("50.00"))
    assert client.name == "Acme"  # the rest of the profile is saved

    models = await api.put("/api/v1/client/ai-models", json={"qa": "gpt-5.4"}, headers=h)
    assert models.status_code == 403 and "plan" in models.json()["detail"]

    # The page is told, so it can show these as set by the plan.
    overview = (await api.get("/api/v1/client", headers=h)).json()
    assert overview["profile"]["plan_id"] == plan["id"]
    assert (await api.get("/api/v1/client/ai-models", headers=h)).json()["set_by_plan"] is True


async def test_the_client_sees_its_plan_and_usage(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    none = await api.get("/api/v1/client/plan", headers=tenant_a.member_headers)
    assert none.status_code == 200 and none.json()["plan"] is None

    plan = await _create(api, platform)
    await _assign(api, platform, tenant_a, plan["id"])
    body = (await api.get("/api/v1/client/plan", headers=tenant_a.member_headers)).json()
    assert body["plan"]["name"] == "Starter" and body["plan"]["leads_per_month"] == 4
    assert (body["leads_this_month"], body["users"]) == (0, 2)


# ---------------------------------------------------------------- what a plan allows


async def test_sourcing_stops_at_the_plans_leads_per_month(
    api: AsyncClient,
    tenant_a: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
) -> None:
    await connect(api, tenant_a)
    plan = await _create(api, platform)  # 4 a month, 3 a day
    await _assign(api, platform, tenant_a, plan["id"])
    providers.apollo.people = [person(n) for n in range(1, 10)]
    now = datetime.now(UTC)  # leads are stored at the real time

    first = await run_sourcing(tenant_a.client.id, now=now)
    assert first.created == 3  # the plan's daily quota
    second = await run_sourcing(tenant_a.client.id, limit=5, now=now)
    assert second.created == 1  # only 1 left of the month's 4
    third = await run_sourcing(tenant_a.client.id, limit=5, now=now)
    assert third.skipped == "monthly lead limit reached"
    assert len(await leads_of(tenant_a)) == 4

    usage = (await api.get("/api/v1/client/plan", headers=tenant_a.admin_headers)).json()
    assert usage["leads_this_month"] == 4


async def test_channels_outside_the_plan_are_not_used(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    async with system_session() as db:
        before = await channel_setups(db, tenant_a.client.id)
    assert "plan" not in (before[Channel.EMAIL].problem or "")

    plan = await _create(api, platform)  # LinkedIn only
    await _assign(api, platform, tenant_a, plan["id"])
    async with system_session() as db:
        after = await channel_setups(db, tenant_a.client.id)
    assert after[Channel.EMAIL].problem == "Email is not part of your plan"
    assert "plan" not in (after[Channel.LINKEDIN].problem or "")


async def test_seats_follow_the_plan(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant
) -> None:
    async with system_session() as db:
        assert await seats_left(db, tenant_a.client.id) is None  # no plan, no limit
    plan = await _create(api, platform, seats=3)
    await _assign(api, platform, tenant_a, plan["id"])
    async with system_session() as db:
        assert await seats_left(db, tenant_a.client.id) == 1  # admin + member seeded
