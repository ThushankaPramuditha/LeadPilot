"""cost_records: DbCostTracker writes per client, RLS isolates, month-to-date totals."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from app.agents.llm import MemoryCostTracker, call_web_research
from app.core.db import system_session, tenant_session
from app.core.tenancy import TenantContext
from app.models import CostRecord, Lead
from app.models.enums import CostKind
from app.services.costs import DbCostTracker, month_to_date_spend
from tests.fakes.llm import FakeOpenAI, load_response
from tests.integration.conftest import SeededTenant


def _ctx(t: SeededTenant) -> TenantContext:
    return TenantContext(client_id=t.client.id, user_id=t.admin.id, role=t.admin.role)


async def test_llm_call_writes_cost_records_for_client_and_lead(tenant_a: SeededTenant) -> None:
    async with system_session() as db:
        lead = Lead(client_id=tenant_a.client.id, email="p@acme.com", source="csv")
        db.add(lead)
        await db.commit()

    fake = FakeOpenAI().reply(load_response("web_research_ok"))
    tracker = DbCostTracker(tenant_a.client.id, lead_id=lead.id)
    await call_web_research("gpt-5", "Research Acme", costs=tracker, client=fake.client)

    async with tenant_session(_ctx(tenant_a)) as db:
        rows = (await db.scalars(select(CostRecord).order_by(CostRecord.kind))).all()
    assert [(r.kind, r.quantity, r.cost_usd, r.lead_id) for r in rows] == [
        (CostKind.LLM_TOKENS, 5800, Decimal("0.014250"), lead.id),
        (CostKind.WEB_SEARCH, 2, Decimal("0.020000"), lead.id),
    ]


async def test_cost_records_are_tenant_isolated(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    memory = MemoryCostTracker()
    fake = FakeOpenAI().reply(load_response("web_research_ok"))
    await call_web_research("gpt-5", "p", costs=memory, client=fake.client)
    await DbCostTracker(tenant_b.client.id).record(memory.entries)

    async with tenant_session(_ctx(tenant_a)) as db:
        assert (await db.scalars(select(CostRecord))).all() == []
        assert await month_to_date_spend(db, _ctx(tenant_a)) == {}

        db.add(
            CostRecord(
                client_id=tenant_b.client.id,
                kind=CostKind.LLM_TOKENS,
                quantity=1,
                cost_usd=Decimal("1"),
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.commit()


async def test_month_to_date_spend_excludes_last_month(tenant_a: SeededTenant) -> None:
    tracker = DbCostTracker(tenant_a.client.id)

    async def one_call() -> None:
        fake = FakeOpenAI().reply(load_response("web_research_ok"))
        await call_web_research("gpt-5", "p", costs=tracker, client=fake.client)

    await one_call()
    async with system_session() as db:  # push the first call's rows into last month
        last_month = datetime.now(UTC).replace(day=1) - timedelta(days=3)
        await db.execute(update(CostRecord).values(created_at=last_month))
        await db.commit()
    await one_call()

    async with tenant_session(_ctx(tenant_a)) as db:
        spend = await month_to_date_spend(db, _ctx(tenant_a))
        assert len((await db.scalars(select(CostRecord))).all()) == 4
    assert spend == {CostKind.LLM_TOKENS: Decimal("0.014250"), CostKind.WEB_SEARCH: Decimal("0.02")}
