"""Company signals from Monid on a qualified lead: stored once, costed, optional."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import CostRecord, Lead
from app.models.enums import EmailStatus, IntegrationProvider, LeadSourceKind, LeadStatus
from app.providers import factory
from app.providers.enrichment.monid import (
    CompanyJobs,
    CompanyPost,
    FundingRound,
    JobPost,
    NewsArticle,
    Technology,
)
from app.providers.http import ProviderAuthError, ProviderError
from app.services.company_signals import add_company_signals
from tests.integration.conftest import SeededTenant, save_platform_key

NOW = datetime(2026, 12, 21, tzinfo=UTC)


class FakeMonid:
    def __init__(self, key: str) -> None:
        self.key = key
        self.calls: list[str] = []
        self.funding_error: Exception | None = None

    async def check_credentials(self) -> bool:
        return self.key == "mo-good-key"

    async def funding_rounds(self, domain: str) -> tuple[list[FundingRound], Decimal]:
        self.calls.append(f"funding:{domain}")
        if self.funding_error:
            raise self.funding_error
        rounds = [FundingRound("Series A", "Series A", 8e6, datetime(2026, 10, 1, tzinfo=UTC), [])]
        return rounds, Decimal("0.012")

    async def company_posts(self, slug: str) -> tuple[list[CompanyPost], Decimal]:
        self.calls.append(f"posts:{slug}")
        post = CompanyPost("We opened a London office", "https://li/p/1", NOW)
        return [post], Decimal("0.00015")

    async def company_jobs(
        self, company_name: str, country: str, **_: str | None
    ) -> tuple[CompanyJobs, Decimal]:
        self.calls.append(f"jobs:{company_name}:{country}")
        posts = [JobPost("Head of Talent", "https://jobs/1", datetime(2026, 12, 1, tzinfo=UTC))]
        return CompanyJobs(posts, 4), Decimal("0.006")

    async def technologies(self, domain: str) -> tuple[list[Technology], Decimal]:
        self.calls.append(f"tech:{domain}")
        return [
            Technology("web_development.javascript_frameworks", "React"),
            Technology("marketing.crm", "HubSpot"),
        ], Decimal("0.012")

    async def company_news(
        self, since: datetime, *, domain: str | None = None, company_name: str | None = None
    ) -> tuple[list[NewsArticle], Decimal]:
        self.calls.append(f"news:{domain}")
        article = NewsArticle("Northwind opens in London", "https://news/1", NOW)
        return [article], Decimal("0.002")

    async def find_email(self, **person: str | None) -> tuple[str | None, Decimal]:
        self.calls.append(f"email:{person['first_name']} {person['last_name']}")
        return "Ana.Perez@Northwind.example", Decimal("0.0195")


@pytest.fixture
def monid(monkeypatch: pytest.MonkeyPatch) -> FakeMonid:
    fake = FakeMonid("mo-good-key")
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.MONID, lambda key: fake)
    return fake


async def add_lead(t: SeededTenant) -> UUID:
    async with system_session() as db:
        lead = Lead(
            client_id=t.client.id,
            first_name="Ana",
            last_name="Perez",
            company_name="Northwind",
            company_domain="northwind.example",
            company_linkedin_url="https://www.linkedin.com/company/northwind",
            location="London, England, United Kingdom",
            signals=[{"kind": "funding", "text": "Raised new funding", "date": None, "url": None}],
            source=LeadSourceKind.APOLLO,
            status=LeadStatus.QUALIFIED,
        )
        db.add(lead)
        await db.commit()
        return lead.id


async def lead_and_costs(lead_id: UUID) -> tuple[Lead, list[CostRecord]]:
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        costs = (await db.scalars(select(CostRecord).where(CostRecord.lead_id == lead_id))).all()
    assert lead is not None
    return lead, list(costs)


async def test_no_monid_key_does_nothing(tenant_a: SeededTenant, monid: FakeMonid) -> None:
    lead_id = await add_lead(tenant_a)
    assert await add_company_signals(tenant_a.client.id, lead_id, now=NOW) == []
    assert monid.calls == []


async def test_signals_are_stored_once_with_their_costs(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, monid: FakeMonid
) -> None:
    await save_platform_key(api, platform, "monid", "mo-good-key")
    lead_id = await add_lead(tenant_a)

    found = await add_company_signals(tenant_a.client.id, lead_id, now=NOW)
    assert [s["kind"] for s in found] == ["funding", "post", "hiring", "tech", "news"]
    assert monid.calls == [
        "funding:northwind.example",
        "posts:northwind",
        "jobs:Northwind:United Kingdom",
        "tech:northwind.example",
        "news:northwind.example",
        "email:Ana Perez",
    ]

    lead, costs = await lead_and_costs(lead_id)
    assert [s["text"] for s in lead.signals or []] == [
        "Raised $8M Series A",  # replaces the plain one from the lead search
        "LinkedIn post: “We opened a London office”",
        "Hiring: Head of Talent (4+ open roles)",
        "Uses HubSpot",  # React is left out: nothing to say about it in a message
        "In the news: Northwind opens in London",
    ]
    # The found email is checked live by the finder: usable for email right away.
    assert lead.email == "ana.perez@northwind.example"
    assert lead.email_status == EmailStatus.VALID
    assert sorted((c.call, c.cost_usd) for c in costs) == [
        ("company_jobs", Decimal("0.006")),
        ("company_news", Decimal("0.002")),
        ("company_posts", Decimal("0.00015")),
        ("find_email", Decimal("0.0195")),
        ("funding_rounds", Decimal("0.012")),
        ("technologies", Decimal("0.012")),
    ]

    # Looked up once: a second research attempt does not pay again.
    assert await add_company_signals(tenant_a.client.id, lead_id, now=NOW) == []
    assert len(monid.calls) == 6


async def test_nothing_found_is_free_and_a_rejected_key_is_paused(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, monid: FakeMonid
) -> None:
    await save_platform_key(api, platform, "monid", "mo-good-key")
    lead_id = await add_lead(tenant_a)
    monid.funding_error = ProviderError("monid", "no data", 404)
    found = await add_company_signals(tenant_a.client.id, lead_id, now=NOW)
    assert [s["kind"] for s in found] == ["post", "hiring", "tech", "news"]
    _, costs = await lead_and_costs(lead_id)
    assert {c.call: c.cost_usd for c in costs}["funding_rounds"] == 0

    other = await add_lead(tenant_a)
    monid.funding_error = ProviderAuthError("monid", "bad key", 401)
    assert await add_company_signals(tenant_a.client.id, other, now=NOW) == []
    keys = (await api.get("/api/v1/admin/platform-keys", headers=platform.admin_headers)).json()
    assert {k["provider"]: k["status"] for k in keys}["monid"] == "invalid"


async def test_an_email_another_lead_has_is_not_reused(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, monid: FakeMonid
) -> None:
    await save_platform_key(api, platform, "monid", "mo-good-key")
    first = await add_lead(tenant_a)
    await add_company_signals(tenant_a.client.id, first, now=NOW)
    second = await add_lead(tenant_a)
    await add_company_signals(tenant_a.client.id, second, now=NOW)
    lead, _ = await lead_and_costs(second)
    assert lead.email is None  # the unique email stays with the first lead


async def test_tech_is_not_looked_up_when_the_search_named_some(
    api: AsyncClient, platform: SeededTenant, tenant_a: SeededTenant, monid: FakeMonid
) -> None:
    await save_platform_key(api, platform, "monid", "mo-good-key")
    lead_id = await add_lead(tenant_a)
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        tech = {"kind": "tech", "text": "Uses Salesforce", "date": None, "url": None}
        lead.signals = [*(lead.signals or []), tech]
        await db.commit()
    await add_company_signals(tenant_a.client.id, lead_id, now=NOW)
    assert "tech:northwind.example" not in monid.calls
