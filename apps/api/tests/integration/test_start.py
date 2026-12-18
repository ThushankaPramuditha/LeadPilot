"""Start / Pause: once onboarding is done the client presses Start; LeadPilot finds
leads right away, then every day, until paused."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.db import system_session
from app.models import AuditLog, Client
from app.tasks.scheduled import clients_to_source
from tests.integration.conftest import FakeProviders, SeededTenant, save_platform_key
from tests.integration.test_plans import PLAN
from tests.integration.test_sourcing_validation import PROFILE


@pytest.fixture
def queued_sourcing(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr("app.api.client.queue_sourcing", lambda c: calls.append(c) or True)
    return calls


async def test_start_runs_sourcing_now_and_daily_until_paused(
    api: AsyncClient,
    tenant_a: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
    queued_sourcing: list[str],
) -> None:
    async with system_session() as db:
        await db.execute(update(Client).values(started_at=None))
        await db.commit()
    h = tenant_a.admin_headers

    early = await api.post("/api/v1/client/start", headers=h)
    assert early.status_code == 422
    for missing in ("choose a plan", "company profile", "lead search"):
        assert missing in early.json()["detail"]
    overview = (await api.get("/api/v1/client", headers=h)).json()
    assert len(overview["setup"]["start_blockers"]) >= 3

    plan = await api.post("/api/v1/admin/plans", json=PLAN, headers=platform.admin_headers)
    await api.put("/api/v1/client/plan", json={"plan_id": plan.json()["id"]}, headers=h)
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    await api.put("/api/v1/client/profile", json=PROFILE, headers=h)
    assert await clients_to_source() == []  # set up, but not started

    member = await api.post("/api/v1/client/start", headers=tenant_a.member_headers)
    assert member.status_code == 403
    started = await api.post("/api/v1/client/start", headers=h)
    assert started.status_code == 200, started.text
    assert started.json()["profile"]["started_at"] is not None
    assert started.json()["setup"]["start_blockers"] == []
    assert queued_sourcing == [str(tenant_a.client.id)]
    assert await clients_to_source() == [tenant_a.client.id]

    paused = await api.post("/api/v1/client/pause", headers=h)
    assert paused.json()["profile"]["started_at"] is None
    assert await clients_to_source() == []

    async with system_session() as db:
        actions = (
            await db.scalars(
                select(AuditLog.action).where(AuditLog.client_id == tenant_a.client.id)
            )
        ).all()
    assert {"client.started", "client.paused"} <= set(actions)
