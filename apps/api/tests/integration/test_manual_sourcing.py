"""Looking for Apollo leads by hand (POST /sourcing/run), and one run per client at a time.
Fake Apollo; the validation task is captured, not run."""

from typing import Any

import pytest
from httpx import AsyncClient

from app.services.sourcing import IN_PROGRESS, one_run_per_client, run_sourcing
from app.tasks import validation as validation_tasks
from tests.integration.conftest import FakeProviders, SeededTenant
from tests.integration.test_sourcing_validation import PROFILE, connect, person


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    queued: list[str] = []
    monkeypatch.setattr(validation_tasks.validate_client, "delay", queued.append)
    return queued


async def test_manual_run_finds_leads_and_queues_their_checks(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, checks: list[str]
) -> None:
    # The daily job is off (quota 0); a run by hand still works with its own limit.
    await connect(api, tenant_a, profile=PROFILE | {"daily_lead_quota": 0})
    providers.apollo.people = [person(n) for n in range(1, 4)]

    resp = await api.post("/api/v1/sourcing/run", json={"limit": 2}, headers=tenant_a.admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["requested"], body["created"], body["credits_used"]) == (2, 2, 2)
    assert body["skipped"] is None and body["error"] is None and body["checks_queued"] is True
    assert checks == [str(tenant_a.client.id)]
    leads = (await api.get("/api/v1/leads", headers=tenant_a.admin_headers)).json()
    assert leads["total"] == 2


async def test_manual_run_reports_why_nothing_was_searched(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, checks: list[str]
) -> None:
    resp = await api.post("/api/v1/sourcing/run", json={"limit": 5}, headers=tenant_a.admin_headers)
    assert resp.status_code == 200
    assert resp.json()["skipped"] == "profile incomplete"
    assert resp.json()["checks_queued"] is False and checks == []


async def test_manual_run_needs_an_admin_and_a_sane_limit(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    url = "/api/v1/sourcing/run"
    assert (
        await api.post(url, json={"limit": 5}, headers=tenant_a.member_headers)
    ).status_code == 403
    for limit in (0, 101):
        resp = await api.post(url, json={"limit": limit}, headers=tenant_a.admin_headers)
        assert resp.status_code == 422


async def test_one_run_per_client_at_a_time(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    providers: FakeProviders,
) -> None:
    await connect(api, tenant_a)
    providers.apollo.people = [person(1)]
    calls_before = list(providers.apollo.calls)

    async with one_run_per_client(tenant_a.client.id) as got:
        assert got
        busy = await run_sourcing(tenant_a.client.id, limit=1)
        assert busy.skipped == IN_PROGRESS
        assert providers.apollo.calls == calls_before  # Apollo never called
        async with one_run_per_client(tenant_b.client.id) as other:
            assert other  # other clients are not blocked

    done = await run_sourcing(tenant_a.client.id, limit=1)
    assert done.created == 1


async def test_queue_down_still_returns_the_leads(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broker_down(*_: Any) -> None:
        raise ConnectionError("redis down")

    monkeypatch.setattr(validation_tasks.validate_client, "delay", broker_down)
    await connect(api, tenant_a)
    providers.apollo.people = [person(1)]
    resp = await api.post("/api/v1/sourcing/run", json={"limit": 1}, headers=tenant_a.admin_headers)
    assert resp.status_code == 200
    assert resp.json()["created"] == 1 and resp.json()["checks_queued"] is False


async def test_autopilot_has_no_manual_run(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    h = tenant_a.admin_headers
    assert (await api.put("/api/v1/client/mode", json={"mode": "autopilot"}, headers=h)).is_success
    assert (await api.get("/api/v1/me", headers=h)).json()["mode"] == "autopilot"

    resp = await api.post("/api/v1/sourcing/run", json={"limit": 1}, headers=h)
    assert resp.status_code == 422 and "Copilot" in resp.json()["detail"]
    assert providers.apollo.calls == ["check_credentials"]  # the key check at setup only
