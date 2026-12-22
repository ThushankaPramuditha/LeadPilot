"""Spend per lead source: costs carry their source, the report adds results to them,
and a weak source stops new paid work once its share of the budget is used."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select

from app.agents.llm.costs import CostEntry
from app.core.db import client_session, system_session
from app.models import CostRecord, Lead
from app.models.client import Client
from app.models.enums import CostKind, LeadSourceKind, LeadStatus
from app.models.lead_status_history import LeadStatusHistory
from app.services.costs import DbCostTracker
from app.services.source_performance import report, source_capped
from tests.integration.conftest import SeededTenant


async def add_leads(client_id, source: LeadSourceKind, n: int, qualified: int) -> list[Lead]:  # type: ignore[no-untyped-def]
    async with system_session() as db:
        leads = [
            Lead(
                client_id=client_id,
                source=source,
                status=LeadStatus.QUALIFIED if i < qualified else LeadStatus.REJECTED,
                linkedin_url=f"https://www.linkedin.com/in/{source.value}-{i}",
            )
            for i in range(n)
        ]
        db.add_all(leads)
        await db.flush()
        db.add_all(
            LeadStatusHistory(
                client_id=client_id,
                lead_id=lead.id,
                from_status=LeadStatus.VERIFIED,
                to_status=LeadStatus.QUALIFIED,
                actor="system",
            )
            for lead in leads[:qualified]
        )
        await db.commit()
        return leads


async def spend(client_id, source: LeadSourceKind | None, usd: str, **kw) -> None:  # type: ignore[no-untyped-def]
    async with system_session() as db:
        db.add(
            CostRecord(
                client_id=client_id,
                source=source,
                kind=kw.get("kind", CostKind.LLM_TOKENS),
                quantity=kw.get("quantity", 1),
                cost_usd=Decimal(usd),
                model=kw.get("model"),
            )
        )
        await db.commit()


async def test_a_lead_cost_carries_the_lead_source(tenant_a: SeededTenant) -> None:
    cid = tenant_a.client.id
    (lead,) = await add_leads(cid, LeadSourceKind.WEBSITE_VISITORS, 1, 1)
    await DbCostTracker(cid, lead.id).record([CostEntry(CostKind.LLM_TOKENS, 10, Decimal("0.01"))])
    await DbCostTracker(cid, source=LeadSourceKind.APOLLO).record(
        [CostEntry(CostKind.DATA_CREDIT, 1, Decimal("0.02"))]
    )
    async with client_session(cid) as db:
        rows = (await db.execute(select(CostRecord.source, CostRecord.lead_id))).all()
    assert sorted((r.source.value, r.lead_id is not None) for r in rows) == [
        ("apollo", False),
        ("website_visitors", True),
    ]


async def test_report_and_cap(api: AsyncClient, tenant_a: SeededTenant) -> None:
    cid = tenant_a.client.id
    async with system_session() as db:
        client = await db.get(Client, cid)
        assert client is not None
        client.monthly_budget_usd = Decimal(50)
        await db.commit()
    await add_leads(cid, LeadSourceKind.APOLLO, 40, 20)
    await add_leads(cid, LeadSourceKind.COMPETITOR_ENGAGEMENT, 40, 1)
    await spend(cid, LeadSourceKind.APOLLO, "2")
    await spend(
        cid, LeadSourceKind.APOLLO, "0", kind=CostKind.DATA_CREDIT, quantity=7, model="apollo"
    )
    await spend(cid, LeadSourceKind.COMPETITOR_ENGAGEMENT, "4")
    await spend(cid, None, "0.30")

    r = await api.get("/api/v1/dashboard/sources", headers=tenant_a.member_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["best"] == "apollo" and Decimal(body["other_spend"]) == Decimal("0.30")
    by = {s["source"]: s for s in body["sources"]}
    assert set(by) == {"apollo", "competitor_engagement"}
    assert (by["apollo"]["leads"], by["apollo"]["qualified"]) == (40, 20)
    assert Decimal(by["apollo"]["cost_per_qualified"]) == Decimal("0.1")
    assert by["apollo"]["unpriced_credits"] == 7 and by["apollo"]["cut_reason"] is None
    weak = by["competitor_engagement"]
    assert weak["cut_reason"] == "a qualified lead costs $4.00, 40x the best source"
    assert Decimal(weak["cap_usd"]) == Decimal(5)

    async with client_session(cid) as db:
        client = await db.get(Client, cid)
        assert client is not None
        assert await source_capped(db, client, LeadSourceKind.APOLLO) is None
        # $4 of its $5 share used: still allowed; $1 more and it waits.
        assert await source_capped(db, client, LeadSourceKind.COMPETITOR_ENGAGEMENT) is None
    await spend(cid, LeadSourceKind.COMPETITOR_ENGAGEMENT, "1")
    async with client_session(cid) as db:
        client = await db.get(Client, cid)
        assert client is not None
        reason = await source_capped(db, client, LeadSourceKind.COMPETITOR_ENGAGEMENT)
        assert reason is not None and reason.startswith("this source's share of the budget")


async def test_old_leads_and_spend_fall_out_of_the_window(tenant_a: SeededTenant) -> None:
    cid = tenant_a.client.id
    leads = await add_leads(cid, LeadSourceKind.APOLLO, 3, 1)
    async with system_session() as db:
        for lead in leads:
            (await db.get(Lead, lead.id)).created_at = datetime.now(UTC) - timedelta(days=40)  # type: ignore[union-attr]
        await db.commit()
        client = await db.get(Client, cid)
        assert client is not None

        assert (await report(db, client)).sources == []
