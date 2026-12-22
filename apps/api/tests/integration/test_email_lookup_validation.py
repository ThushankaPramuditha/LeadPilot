"""CSV leads with only a name and company: email looked up in validation, if they fit."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import CostRecord
from app.models.enums import EmailStatus, IntegrationProvider, LeadStatus
from app.providers import factory
from app.services.validation import validate_leads
from tests.integration.conftest import FakeProviders, SeededTenant, get_platform, save_platform_key
from tests.integration.test_sourcing_validation import connect, leads_of

CSV = (
    b"first_name,last_name,title,company,website,location\n"
    b"Dana,Lee,Director of Sales,Buyer Co,buyer.example,United States\n"
    b"Sam,Fox,Office Assistant,Other Co,other.example,United States\n"
    b"Kim,Park,VP of Sales,Nomail Inc,,United States\n"
)


class FakeFinder:
    def __init__(self, key: str) -> None:
        self.key = key
        self.calls: list[dict[str, str | None]] = []

    async def check_credentials(self) -> bool:
        return True

    async def find_email(self, **person: str | None) -> tuple[str | None, Decimal]:
        self.calls.append(person)
        if person["last_name"] == "Lee":
            return "Dana.Lee@buyer.example", Decimal("0.0195")
        return None, Decimal(0)


@pytest.fixture
def finder(monkeypatch: pytest.MonkeyPatch) -> FakeFinder:
    fake = FakeFinder("mo-good-key")
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.MONID, lambda key: fake)
    return fake


async def upload(api: AsyncClient, t: SeededTenant) -> None:
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("list.csv", CSV, "text/csv")},
        headers=t.admin_headers,
    )
    assert resp.status_code == 200 and resp.json()["created"] == 3, resp.text


async def test_emails_are_looked_up_only_for_leads_that_fit(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, finder: FakeFinder
) -> None:
    await connect(api, tenant_a)
    await save_platform_key(api, await get_platform(), "monid", "mo-good-key")
    await upload(api, tenant_a)

    run = await validate_leads(tenant_a.client.id)
    assert run.qualified == 1 and run.rejected == 2
    # The poor fit (Office Assistant) was never looked up: no money spent on it.
    assert sorted(str(c["last_name"]) for c in finder.calls) == ["Lee", "Park"]
    park = next(c for c in finder.calls if c["last_name"] == "Park")
    assert park["company_name"] == "Nomail Inc" and park["domain"] is None

    leads = {lead.last_name: lead for lead in (await leads_of(tenant_a)).values()}
    dana = leads["Lee"]
    assert dana.status == LeadStatus.QUALIFIED
    assert dana.email == "dana.lee@buyer.example" and dana.email_status == EmailStatus.VALID
    assert leads["Park"].status == LeadStatus.REJECTED
    assert leads["Fox"].status == LeadStatus.REJECTED
    assert [
        c for c in providers.verifier.calls if c != "check_credentials"
    ] == []  # already checked

    async with system_session() as db:
        costs = (await db.scalars(select(CostRecord).where(CostRecord.model == "monid"))).all()
    assert sorted((c.call, c.cost_usd) for c in costs) == [
        ("find_email", Decimal("0")),
        ("find_email", Decimal("0.0195")),
    ]


async def test_without_the_finder_they_are_rejected(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    await upload(api, tenant_a)
    run = await validate_leads(tenant_a.client.id)
    assert run.qualified == 0 and run.rejected == 3
    reasons = {lead.last_name: lead.status_reason for lead in (await leads_of(tenant_a)).values()}
    assert "email finder is not set up" in (reasons["Lee"] or "")
