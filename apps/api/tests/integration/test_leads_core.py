"""Milestone 2: CSV upload, leads API, status transitions, suppression checks."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session, tenant_session
from app.core.errors import InvalidTransition
from app.core.tenancy import TenantContext
from app.models import Lead, LeadStatusHistory, Suppression
from app.models.enums import LeadStatus, SuppressionReason
from app.services.lead_status import transition
from app.services.suppression import find_suppression
from tests.integration.conftest import SeededTenant

LEADS_CSV = b"""first_name,last_name,title,company,website,email,linkedin_url,employees,country
Jane,Doe,VP Sales,Acme,acme.com,jane@acme.com,linkedin.com/in/jane,200,United States
Raj,Patel,CTO,Initech,initech.com,raj@initech.com,,50,Canada
Li,Wei,Head of Growth,Globex,globex.com,,https://www.linkedin.com/in/liwei/,900,United States
Dup,InFile,Engineer,Acme,acme.com,JANE@ACME.COM,,,
Bad,Row,,,,not-an-email,,,
"""


def _ctx(t: SeededTenant) -> TenantContext:
    return TenantContext(client_id=t.client.id, user_id=t.admin.id, role=t.admin.role)


async def _upload_leads(api: AsyncClient, t: SeededTenant, content: bytes = LEADS_CSV) -> dict:
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("leads.csv", content, "text/csv")},
        headers=t.member_headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------- uploads


async def test_upload_leads_creates_dedupes_and_reports(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    result = await _upload_leads(api, tenant_a)
    assert result["created"] == 3
    assert result["duplicates"] == 1  # JANE@ACME.COM repeats row 1
    assert result["invalid"] == 1
    assert result["errors"] == [{"row": 5, "error": "invalid email: 'not-an-email'"}]

    again = await _upload_leads(api, tenant_a)
    assert (again["created"], again["duplicates"]) == (0, 4)

    async with tenant_session(_ctx(tenant_a)) as db:
        leads = (await db.scalars(select(Lead))).all()
        history = (await db.scalars(select(LeadStatusHistory))).all()
    assert {lead.status for lead in leads} == {LeadStatus.NEW}
    assert {lead.source_ref for lead in leads} == {
        "leads.csv#row1",
        "leads.csv#row2",
        "leads.csv#row3",
    }
    assert len(history) == 3
    assert all(h.from_status is None and h.to_status == LeadStatus.NEW for h in history)
    assert all(h.actor == f"user:{tenant_a.member.id}" for h in history)


async def test_same_lead_allowed_in_different_tenants(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    assert (await _upload_leads(api, tenant_a))["created"] == 3
    assert (await _upload_leads(api, tenant_b))["created"] == 3


async def test_upload_rejects_unusable_file(api: AsyncClient, tenant_a: SeededTenant) -> None:
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("x.csv", b"foo,bar\n1,2", "text/csv")},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 422
    assert "No recognised columns" in resp.json()["detail"]


async def test_upload_suppressions(api: AsyncClient, tenant_a: SeededTenant) -> None:
    content = b"email,domain,linkedin\nceo@rival.com,rival.com,\n,rival.com,\n,,linkedin.com/in/x"
    resp = await api.post(
        "/api/v1/uploads/suppressions",
        files={"file": ("s.csv", content, "text/csv")},
        data={"reason": "competitor"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() | {"errors": None} == {
        "created": 3,
        "duplicates": 1,
        "invalid": 0,
        "errors": None,
    }


async def test_upload_suppressions_rejects_unsubscribed_reason(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    resp = await api.post(
        "/api/v1/uploads/suppressions",
        files={"file": ("s.csv", b"email\na@b.com", "text/csv")},
        data={"reason": "unsubscribed"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------- leads API


async def test_list_leads_filters_and_paginates(api: AsyncClient, tenant_a: SeededTenant) -> None:
    await _upload_leads(api, tenant_a)
    h = tenant_a.member_headers

    page = (await api.get("/api/v1/leads?limit=2", headers=h)).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    rest = (await api.get("/api/v1/leads?limit=2&offset=2", headers=h)).json()
    assert len(rest["items"]) == 1
    all_ids = {x["id"] for x in page["items"]} | {x["id"] for x in rest["items"]}
    assert len(all_ids) == 3

    email_only = (await api.get("/api/v1/leads?channel=email", headers=h)).json()
    assert {x["email"] for x in email_only["items"]} == {"jane@acme.com", "raj@initech.com"}
    linkedin = (await api.get("/api/v1/leads?channel=linkedin", headers=h)).json()
    assert linkedin["total"] == 2

    assert (await api.get("/api/v1/leads?status=new&status=rejected", headers=h)).json()[
        "total"
    ] == 3
    assert (await api.get("/api/v1/leads?status=qualified", headers=h)).json()["total"] == 0
    assert (await api.get("/api/v1/leads?min_score=10", headers=h)).json()["total"] == 0
    assert (await api.get("/api/v1/leads?source=csv", headers=h)).json()["total"] == 3
    assert (await api.get("/api/v1/leads?min_score=101", headers=h)).status_code == 422


async def test_get_lead_detail_with_history(api: AsyncClient, tenant_a: SeededTenant) -> None:
    await _upload_leads(api, tenant_a)
    h = tenant_a.member_headers
    lead_id = (await api.get("/api/v1/leads?channel=email&limit=1", headers=h)).json()["items"][0][
        "id"
    ]

    detail = (await api.get(f"/api/v1/leads/{lead_id}", headers=h)).json()
    assert detail["id"] == lead_id
    assert detail["source_ref"].startswith("leads.csv#row")
    assert [x["to_status"] for x in detail["history"]] == ["new"]


# ---------------------------------------------------------------- transition()


async def _first_lead(t: SeededTenant) -> Lead:
    async with system_session() as db:
        lead = Lead(client_id=t.client.id, email="x@acme.com", source="csv")
        db.add(lead)
        await db.commit()
        return lead


async def test_transition_writes_history(tenant_a: SeededTenant) -> None:
    lead = await _first_lead(tenant_a)
    async with tenant_session(_ctx(tenant_a)) as db:
        lead = await db.get_one(Lead, lead.id)
        await transition(db, lead, LeadStatus.VERIFIED, "checks passed", "system")
        await transition(db, lead, LeadStatus.REJECTED, "score below threshold", "system")
        await db.commit()

    async with tenant_session(_ctx(tenant_a)) as db:
        stored = await db.get_one(Lead, lead.id)
        history = (
            await db.scalars(select(LeadStatusHistory).order_by(LeadStatusHistory.created_at))
        ).all()
    assert stored.status == LeadStatus.REJECTED
    assert stored.rejected_reason == "score below threshold"
    assert [(h.from_status, h.to_status) for h in history] == [
        (LeadStatus.NEW, LeadStatus.VERIFIED),
        (LeadStatus.VERIFIED, LeadStatus.REJECTED),
    ]


async def test_transition_rejects_invalid_move(tenant_a: SeededTenant) -> None:
    lead = await _first_lead(tenant_a)
    async with tenant_session(_ctx(tenant_a)) as db:
        lead = await db.get_one(Lead, lead.id)
        with pytest.raises(InvalidTransition):
            await transition(db, lead, LeadStatus.APPROVED, None, "system")
        assert (await db.scalars(select(LeadStatusHistory))).all() == []


async def test_transition_uses_current_db_status(tenant_a: SeededTenant) -> None:
    """A stale in-memory status must not allow a move the database state forbids."""
    lead = await _first_lead(tenant_a)
    async with tenant_session(_ctx(tenant_a)) as db_one:
        stale = await db_one.get_one(Lead, lead.id)  # status NEW in memory
        async with tenant_session(_ctx(tenant_a)) as db_two:
            fresh = await db_two.get_one(Lead, lead.id)
            await transition(db_two, fresh, LeadStatus.REJECTED, "dup", "system")
            await db_two.commit()
        with pytest.raises(InvalidTransition):
            await transition(db_one, stale, LeadStatus.VERIFIED, None, "system")


# ---------------------------------------------------------------- suppression


async def test_find_suppression_matches_client_and_global_rows(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    async with system_session() as db:
        db.add_all(
            [
                Suppression(
                    client_id=tenant_a.client.id,
                    email="ceo@acme.com",
                    reason=SuppressionReason.CUSTOMER,
                ),
                Suppression(
                    client_id=tenant_a.client.id,
                    domain="rival.com",
                    reason=SuppressionReason.COMPETITOR,
                ),
                Suppression(
                    client_id=tenant_a.client.id,
                    linkedin_url="https://www.linkedin.com/in/no",
                    reason=SuppressionReason.DO_NOT_CONTACT,
                ),
                Suppression(
                    client_id=None, domain="global.com", reason=SuppressionReason.DO_NOT_CONTACT
                ),
                Suppression(
                    client_id=tenant_b.client.id,
                    email="only-b@b.com",
                    reason=SuppressionReason.CUSTOMER,
                ),
            ]
        )
        await db.commit()

    async with tenant_session(_ctx(tenant_a)) as db:

        async def check(**kw: str | None) -> tuple[str, bool] | None:
            args = {"email": None, "company_domain": None, "linkedin_url": None} | kw
            m = await find_suppression(db, _ctx(tenant_a), **args)
            return (m.matched_on, m.is_global) if m else None

        assert await check(email="ceo@acme.com") == ("email", False)
        assert await check(email="anyone@rival.com") == ("domain", False)  # domain of email
        assert await check(company_domain="rival.com") == ("domain", False)
        assert await check(linkedin_url="https://www.linkedin.com/in/no") == ("linkedin_url", False)
        assert await check(email="x@global.com") == ("domain", True)
        assert await check(email="only-b@b.com") is None  # other tenant's list
        assert await check(email="fine@acme.com") is None
        assert await check() is None
