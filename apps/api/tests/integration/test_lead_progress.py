"""Pipeline progress for a batch of leads (POST /leads/progress), and the lead ids and
queued checks that uploads and Apollo runs return for it."""

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from app.core.db import system_session
from app.models import Lead, MessageSet
from app.models.enums import LeadStatus
from app.services.leads import stage_of
from app.tasks import validation as validation_tasks
from tests.integration.conftest import SeededTenant
from tests.integration.test_research import add_lead


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    queued: list[str] = []
    monkeypatch.setattr(validation_tasks.validate_client, "delay", queued.append)
    return queued


async def with_messages(t: SeededTenant, lead_id: UUID) -> None:
    async with system_session() as db:
        db.add(
            MessageSet(
                client_id=t.client.id,
                lead_id=lead_id,
                version=1,
                variables={"li_invite": "Hi"},
                qa_passed=True,
                created_by="system:writing",
            )
        )
        await db.commit()


def test_stage_for_every_status() -> None:
    for status in LeadStatus:
        assert stage_of(status, False)  # every status maps to a stage
    assert stage_of(LeadStatus.RESEARCHED, False) == "writing"
    assert stage_of(LeadStatus.RESEARCHED, True) == "review"
    assert stage_of(LeadStatus.VERIFIED, False) == "checking"


async def test_progress_counts_stages_in_order_given(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    checking = await add_lead(tenant_a, LeadStatus.NEW, n=1)
    researching = await add_lead(tenant_a, LeadStatus.QUALIFIED, n=2)
    writing = await add_lead(tenant_a, LeadStatus.RESEARCHED, n=3)
    review = await add_lead(tenant_a, LeadStatus.RESEARCHED, n=4)
    await with_messages(tenant_a, review)
    rejected = await add_lead(tenant_a, LeadStatus.REJECTED, n=5)
    async with system_session() as db:
        await db.execute(
            update(Lead).where(Lead.id == rejected).values(rejected_reason="ICP score 40 < 60")
        )
        await db.commit()
    other_client = await add_lead(tenant_b, LeadStatus.NEW, n=6)

    ids = [review, checking, researching, writing, rejected, other_client, uuid4(), checking]
    resp = await api.post(
        "/api/v1/leads/progress",
        json={"lead_ids": [str(i) for i in ids]},
        headers=tenant_a.member_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 5
    assert body["stages"] == {
        "checking": 1,
        "researching": 1,
        "writing": 1,
        "review": 1,
        "approved": 0,
        "sent": 0,
        "rejected": 1,
    }
    assert [x["id"] for x in body["leads"]] == [
        str(i) for i in (review, checking, researching, writing, rejected)
    ]
    reasons = {x["stage"]: x["reason"] for x in body["leads"]}
    assert reasons["rejected"] == "ICP score 40 < 60" and reasons["checking"] is None


async def test_progress_limits(api: AsyncClient, tenant_a: SeededTenant) -> None:
    url, h = "/api/v1/leads/progress", tenant_a.member_headers
    assert (await api.post(url, json={"lead_ids": []}, headers=h)).status_code == 422
    too_many = [str(uuid4()) for _ in range(1001)]
    assert (await api.post(url, json={"lead_ids": too_many}, headers=h)).status_code == 422


async def test_upload_returns_lead_ids_and_queues_checks(
    api: AsyncClient, tenant_a: SeededTenant, checks: list[str]
) -> None:
    csv = b"email,first_name\nana@northwind.example,Ana\nbo@northwind.example,Bo\n"
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("batch.csv", csv, "text/csv")},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 2 and len(body["lead_ids"]) == 2 and body["checks_queued"] is True
    assert checks == [str(tenant_a.client.id)]

    again = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("batch.csv", csv, "text/csv")},
        headers=tenant_a.admin_headers,
    )
    assert again.json()["lead_ids"] == [] and again.json()["checks_queued"] is False
    assert len(checks) == 1  # nothing new, nothing queued
