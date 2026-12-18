"""Design round 2: replies per week for the dashboard chart, and lead text search."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from httpx import AsyncClient

from app.core.db import system_session
from app.core.tenancy import TenantContext
from app.models import Lead, Reply
from app.models.enums import Channel, LeadSourceKind, LeadStatus
from app.services.reports import replies_by_week
from tests.integration.conftest import SeededTenant
from tests.integration.test_research import add_lead

# A Wednesday, so the current week started on Monday 2026-12-14.
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=UTC)


async def reply_at(t: SeededTenant, lead_id: UUID, at: datetime, label: str | None) -> None:
    async with system_session() as db:
        db.add(
            Reply(
                client_id=t.client.id,
                lead_id=lead_id,
                channel=Channel.EMAIL,
                text="Thanks",
                received_at=at,
                classification=label,
            )
        )
        await db.commit()


async def test_replies_by_week_fills_gaps_and_counts_interested(
    tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    lead = await add_lead(tenant_a, LeadStatus.REPLIED)
    await reply_at(tenant_a, lead, NOW - timedelta(hours=1), "interested")
    await reply_at(tenant_a, lead, datetime(2026, 12, 14, 0, 30, tzinfo=UTC), "not_now")
    await reply_at(tenant_a, lead, datetime(2026, 12, 13, 23, 30, tzinfo=UTC), "interested")
    await reply_at(tenant_a, lead, NOW - timedelta(weeks=3), None)
    await reply_at(tenant_a, lead, NOW - timedelta(weeks=20), "interested")  # outside window
    other = await add_lead(tenant_b, LeadStatus.REPLIED)
    await reply_at(tenant_b, other, NOW, "interested")

    async with system_session() as db:
        weeks = await replies_by_week(
            db, TenantContext.system(tenant_a.client.id), weeks=4, now=NOW
        )

    assert [w.week_start for w in weeks] == [
        date(2026, 11, 23),
        date(2026, 11, 30),
        date(2026, 12, 7),
        date(2026, 12, 14),
    ]
    assert [(w.replies, w.interested) for w in weeks] == [(1, 0), (0, 0), (1, 1), (2, 1)]


async def test_replies_endpoint_shape_and_limits(api: AsyncClient, tenant_a: SeededTenant) -> None:
    h = tenant_a.member_headers
    resp = await api.get("/api/v1/dashboard/replies", headers=h)
    assert resp.status_code == 200, resp.text
    weeks = resp.json()["weeks"]
    assert len(weeks) == 12 and all(w["replies"] == 0 for w in weeks)
    assert date.fromisoformat(weeks[-1]["week_start"]).weekday() == 0
    assert (await api.get("/api/v1/dashboard/replies?weeks=53", headers=h)).status_code == 422


async def test_lead_search(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    await add_lead(tenant_a, n=1)  # Ana Perez1, VP of Sales at Northwind
    async with system_session() as db:
        db.add(
            Lead(
                client_id=tenant_a.client.id,
                first_name="Li",
                last_name="Wei",
                title="Head of 100% Growth",
                company_name="Globex",
                email="li@globex.example",
                source=LeadSourceKind.CSV,
            )
        )
        await db.commit()
    await add_lead(tenant_b, n=9)

    async def names(q: str) -> list[str]:
        resp = await api.get("/api/v1/leads", params={"q": q}, headers=tenant_a.member_headers)
        assert resp.status_code == 200, resp.text
        return sorted(f"{x['first_name']} {x['last_name']}" for x in resp.json()["items"])

    assert await names("ana perez") == ["Ana Perez1"]  # first + last name
    assert await names("NORTHWIND") == ["Ana Perez1"]
    assert await names("globex.example") == ["Li Wei"]
    assert await names("vp of") == ["Ana Perez1"]
    assert await names("100%") == ["Li Wei"]
    assert await names("%%") == []  # literal, not a wildcard
    assert await names("_") == []
    assert await names("perez9") == []  # the other tenant's lead
    assert len(await names("  ")) == 2  # blank means no filter
    too_long = await api.get(
        "/api/v1/leads", params={"q": "x" * 101}, headers=tenant_a.member_headers
    )
    assert too_long.status_code == 422
