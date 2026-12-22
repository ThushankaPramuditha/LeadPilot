"""Milestone 6: research a qualified lead, store the brief, reuse company notes."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import CompanyResearchCache, CostRecord, Lead, ResearchBriefRecord
from app.models.enums import LeadSourceKind, LeadStatus
from app.services.research import leads_awaiting_research, research_lead
from tests.fakes.llm import FakeOpenAI, error_body, structured_response
from tests.fakes.research import brief_payload, sectioned_web_body, web_body
from tests.integration.conftest import SeededTenant

COMPANY_URL = "https://news.example.com/northwind-series-b?utm_source=openai"
PERSON_URL = "https://www.linkedin.com/in/ana-perez-123"


async def add_lead(t: SeededTenant, status: LeadStatus = LeadStatus.QUALIFIED, n: int = 1) -> UUID:
    async with system_session() as db:
        client = await db.get(type(t.client), t.client.id)
        assert client is not None
        client.offer = "Outbound pipeline for SaaS"
        lead = Lead(
            client_id=t.client.id,
            first_name="Ana",
            last_name=f"Perez{n}",
            title="VP of Sales",
            company_name="Northwind",
            company_domain="northwind.example",
            email=f"ana{n}@northwind.example",
            source=LeadSourceKind.CSV,
            status=status,
        )
        db.add(lead)
        await db.commit()
        return lead.id


def full_run(**brief: object) -> FakeOpenAI:
    return (
        FakeOpenAI()
        .reply(
            sectioned_web_body(
                "Northwind raised a Series B.", [COMPANY_URL], "Ana leads sales.", [PERSON_URL]
            )
        )
        .reply(structured_response(brief_payload(**brief)))
    )


async def test_research_stores_brief_costs_and_shared_company_notes(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    lead_id = await add_lead(tenant_a)
    assert await leads_awaiting_research(tenant_a.client.id) == [lead_id]

    run = await research_lead(tenant_a.client.id, lead_id, llm=full_run().client)
    assert run.outcome == "researched"

    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None and lead.status == LeadStatus.QUALIFIED  # until messages exist
        record = await db.scalar(select(ResearchBriefRecord))
        assert record is not None and record.client_id == tenant_a.client.id
        assert [h["hook"] for h in record.brief["personalization_hooks"]] == [
            "Congrats on the Series B"
        ]
        assert record.models["company_cached"] is False
        costs = (await db.scalars(select(CostRecord))).all()
        assert costs and {c.lead_id for c in costs} == {lead_id}
        # One web search call and one structuring call, each with its token breakdown.
        assert sorted({c.call for c in costs}) == ["research_brief", "research_web"]
        brief_cost = next(c for c in costs if c.call == "research_brief")
        assert (brief_cost.input_tokens, brief_cost.cached_tokens) == (1200, 200)
        cache = await db.scalar(select(CompanyResearchCache))
        assert cache is not None and cache.company_domain == "northwind.example"

    # The lead page shows the brief.
    detail = (await api.get(f"/api/v1/leads/{lead_id}", headers=tenant_a.admin_headers)).json()
    assert detail["research"]["brief"]["company_summary"].startswith("Northwind makes")
    assert float(detail["cost_usd"]) > 0  # the per-lead total
    assert {s["url"] for s in detail["research"]["sources"]} == {COMPANY_URL, PERSON_URL}

    # Idempotent: a second run spends nothing.
    again = await research_lead(tenant_a.client.id, lead_id, llm=FakeOpenAI().client)
    assert (again.outcome, again.reason) == ("skipped", "already researched")
    assert await leads_awaiting_research(tenant_a.client.id) == []

    # Another client's lead at the same company reuses the company notes.
    other = await add_lead(tenant_b)
    fake = (
        FakeOpenAI()
        .reply(web_body("PERSON\nAna leads sales.", [PERSON_URL]))
        .reply(structured_response(brief_payload()))
    )
    assert (await research_lead(tenant_b.client.id, other, llm=fake.client)).outcome == (
        "researched"
    )
    assert len(fake.requests) == 2


async def test_expired_company_notes_are_researched_again(tenant_a: SeededTenant) -> None:
    first = await add_lead(tenant_a, n=1)
    second = await add_lead(tenant_a, n=2)
    await research_lead(tenant_a.client.id, first, llm=full_run().client)

    later = datetime.now(UTC) + timedelta(days=31)  # RESEARCH_CACHE_TTL_DAYS=30
    fake = full_run()
    await research_lead(tenant_a.client.id, second, llm=fake.client, now=later)
    assert len(fake.requests) == 2 and "Include person research: yes" in fake.requests[0]["input"]


async def test_do_not_contact_flag_rejects_the_lead(tenant_a: SeededTenant) -> None:
    lead_id = await add_lead(tenant_a)
    flag = {"reason": "left_company", "evidence": "Moved to Contoso in 2026", "source_url": ""}
    run = await research_lead(
        tenant_a.client.id, lead_id, llm=full_run(do_not_contact_flags=[flag]).client
    )
    assert (run.outcome, run.reason) == ("rejected", "left_company")
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None and lead.status == LeadStatus.REJECTED
        assert lead.rejected_reason == "do not contact: left_company"
        assert await db.scalar(select(ResearchBriefRecord.id)) is not None  # brief kept


async def test_ai_failure_leaves_the_lead_for_later(tenant_a: SeededTenant) -> None:
    lead_id = await add_lead(tenant_a)
    fake = FakeOpenAI().reply(error_body("bad request", type_="invalid_request_error"), 400)
    fake.reply(error_body("bad request", type_="invalid_request_error"), 400)
    run = await research_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert run.outcome == "failed"
    async with system_session() as db:
        assert await db.scalar(select(ResearchBriefRecord.id)) is None
        lead = await db.get(Lead, lead_id)
        assert lead is not None and lead.status == LeadStatus.QUALIFIED
    assert await leads_awaiting_research(tenant_a.client.id) == [lead_id]


async def test_only_qualified_leads_are_researched(tenant_a: SeededTenant) -> None:
    lead_id = await add_lead(tenant_a, status=LeadStatus.VERIFIED)
    run = await research_lead(tenant_a.client.id, lead_id, llm=FakeOpenAI().client)
    assert (run.outcome, run.reason) == ("skipped", "lead is verified")
    # A lead id from another client is not found under this client.
    assert (await research_lead(UUID(int=1), lead_id, llm=FakeOpenAI().client)).outcome == (
        "skipped"
    )
