"""Sales Navigator lists: start an order, poll it, import its people. Fake Vayne."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import Client, CostRecord, Lead, SalesNavOrder
from app.models.enums import ClientMode, IntegrationProvider, LeadSourceKind, LeadStatus
from app.providers import factory
from app.providers.base import RawLead
from app.providers.http import ProviderError
from app.providers.sources.vayne import VayneOrder
from app.services.sales_nav import poll_orders
from tests.integration.conftest import SeededTenant, get_platform, save_platform_key

SEARCH = "https://www.linkedin.com/sales/search/people?query=(filters%3AList())"
URL = "/api/v1/sourcing/sales-nav"


class FakeVayne:
    def __init__(self, key: str) -> None:
        self.key = key
        self.orders: dict[str, VayneOrder] = {}
        self.created: list[tuple[str, str, int]] = []
        self.refuse: ProviderError | None = None
        self.people: list[RawLead] = []

    async def check_credentials(self) -> bool:
        return self.key == "vy-good-key"

    async def create_order(self, search_url: str, reference: str, limit: int) -> VayneOrder:
        if self.refuse:
            raise self.refuse
        self.created.append((search_url, reference, limit))
        order = VayneOrder("ss_1", "queued", 0, None, None, None, None)
        self.orders["ss_1"] = order
        return order

    async def get_order(self, order_id: str) -> VayneOrder:
        return self.orders[order_id]

    async def download(self, file_url: str) -> list[RawLead]:
        return self.people


@pytest.fixture
def vayne(monkeypatch: pytest.MonkeyPatch) -> FakeVayne:
    fake = FakeVayne("vy-good-key")
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.VAYNE, lambda key: fake)
    return fake


def person(n: int) -> RawLead:
    return RawLead(
        source_ref=f"vayne:person-{n}",
        first_name=f"Person{n}",
        last_name="Test",
        title="Head of People",
        company_name=f"Company {n}",
        linkedin_url=f"https://www.linkedin.com/in/person-{n}/",
        location="London, England, United Kingdom",
    )


async def test_not_set_up_bad_url_and_autopilot_are_refused(
    api: AsyncClient, tenant_a: SeededTenant, vayne: FakeVayne
) -> None:
    h = tenant_a.admin_headers
    resp = await api.post(URL, json={"search_url": SEARCH, "limit": 100}, headers=h)
    assert resp.status_code == 422 and "not set up" in resp.text

    await save_platform_key(api, await get_platform(), "vayne", "vy-good-key")
    bad = await api.post(
        URL, json={"search_url": "https://www.linkedin.com/in/ana", "limit": 100}, headers=h
    )
    assert bad.status_code == 422 and "people search" in bad.text
    small = await api.post(URL, json={"search_url": SEARCH, "limit": 5}, headers=h)
    assert small.status_code == 422  # 25 at least (Vayne charges 25 anyway)

    async with system_session() as db:
        client = await db.get(Client, tenant_a.client.id)
        assert client is not None
        client.mode = ClientMode.AUTOPILOT
        await db.commit()
    auto = await api.post(URL, json={"search_url": SEARCH, "limit": 100}, headers=h)
    assert auto.status_code == 422 and "Copilot" in auto.text
    assert vayne.created == []


async def test_an_order_is_started_polled_and_imported(
    api: AsyncClient, tenant_a: SeededTenant, vayne: FakeVayne, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "vayne_usd_per_credit", Decimal("0.0025"))
    await save_platform_key(api, await get_platform(), "vayne", "vy-good-key")
    h = tenant_a.admin_headers
    resp = await api.post(URL, json={"search_url": SEARCH, "limit": 100}, headers=h)
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["status"] == "queued" and order["limit"] == 100
    [(sent_url, reference, limit)] = vayne.created
    assert sent_url == SEARCH and reference == f"leadpilot-{order['id']}" and limit == 100

    # Still running: nothing imported.
    vayne.orders["ss_1"] = VayneOrder("ss_1", "scraping", 12, 40, None, None, None)
    run = await poll_orders()
    assert run.imported == 0
    listed = (await api.get(URL, headers=tenant_a.member_headers)).json()
    assert listed[0]["status"] == "scraping" and listed[0]["scraped"] == 12

    # Finished: its people become new leads; a second poll does nothing.
    vayne.people = [person(1), person(2), person(2)]
    vayne.orders["ss_1"] = VayneOrder("ss_1", "completed", 3, 3, 50, "https://f/x.csv", None)
    run = await poll_orders()
    assert run.imported == 1 and len(run.created[tenant_a.client.id]) == 2
    assert (await poll_orders()).checked == 0

    async with system_session() as db:
        leads = (await db.scalars(select(Lead).where(Lead.client_id == tenant_a.client.id))).all()
        stored = await db.scalar(select(SalesNavOrder))
        costs = (await db.scalars(select(CostRecord).where(CostRecord.model == "vayne"))).all()
    assert {lead.source for lead in leads} == {LeadSourceKind.SALES_NAV}
    assert {lead.status for lead in leads} == {LeadStatus.NEW}
    assert stored is not None and stored.status == "imported"
    assert (stored.leads_created, stored.duplicates) == (2, 1)
    assert [(c.quantity, c.cost_usd) for c in costs] == [(50, Decimal("0.125"))]


async def test_a_refused_or_failed_order_says_why(
    api: AsyncClient, tenant_a: SeededTenant, vayne: FakeVayne
) -> None:
    await save_platform_key(api, await get_platform(), "vayne", "vy-good-key")
    h = tenant_a.admin_headers
    vayne.refuse = ProviderError("vayne", "cookieless access is not enabled", 403)
    resp = await api.post(URL, json={"search_url": SEARCH, "limit": 100}, headers=h)
    assert resp.status_code == 422 and "cookieless access" in resp.text
    listed = (await api.get(URL, headers=h)).json()
    assert listed[0]["status"] == "failed"
    keys = (
        await api.get("/api/v1/admin/platform-keys", headers=(await get_platform()).admin_headers)
    ).json()
    assert {k["provider"]: k["status"] for k in keys}["vayne"] == "active"  # key kept

    vayne.refuse = None
    assert (await api.post(URL, json={"search_url": SEARCH, "limit": 100}, headers=h)).is_success
    vayne.orders["ss_1"] = VayneOrder("ss_1", "failed", 0, None, None, None, "search too broad")
    run = await poll_orders(datetime.now(UTC) + timedelta(minutes=1))
    assert run.imported == 0
    listed = (await api.get(URL, headers=h)).json()
    assert listed[0]["status"] == "failed" and listed[0]["error"] == "search too broad"
    assert listed[0]["finished_at"] is not None
