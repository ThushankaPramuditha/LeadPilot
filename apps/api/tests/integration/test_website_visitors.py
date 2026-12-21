"""Snitcher webhook (signed) and website visitors becoming leads. No real calls."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.db import system_session
from app.models import Lead
from app.models.enums import LeadSourceKind, LeadStatus
from app.providers.visitors.snitcher import parse_visits
from app.services.website_visitors import handle_visits
from app.tasks import visitors as visitor_tasks
from tests.integration.conftest import FakeProviders, SeededTenant, get_platform
from tests.integration.test_sourcing_validation import connect, leads_of, person

SECRET = "snitcher-secret-123456"
NOW = datetime(2026, 12, 21, tzinfo=UTC)


def payload(*domains: str) -> dict[str, Any]:
    return {
        "event": "new_session",
        "subjects": [
            {
                "last_seen": "2026-12-20T10:30:00+00:00",
                "unique_pages_visited": ["https://teamrocket.example/pricing"],
                "company": {"name": d, "domain": d},
            }
            for d in domains
        ],
    }


def signed(body: bytes, secret: str = SECRET) -> dict[str, str]:
    return {
        "Signature": hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(),
        "Content-Type": "application/json",
    }


async def set_secret(api: AsyncClient, t: SeededTenant) -> None:
    resp = await api.put(
        f"/api/v1/admin/clients/{t.client.id}/keys/snitcher",
        json={"api_key": SECRET},
        headers=(await get_platform()).admin_headers,
    )
    assert resp.status_code == 200, resp.text


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        visitor_tasks.handle_visits, "apply_async", lambda args, **_: calls.append(args)
    )
    return calls


async def test_only_a_signed_delivery_is_accepted(
    api: AsyncClient, tenant_a: SeededTenant, queued: list[tuple[Any, ...]]
) -> None:
    url = f"/webhooks/snitcher/{tenant_a.client.id}"
    body = json.dumps(payload("acme.example")).encode()
    # No secret saved yet: refused like a wrong signature.
    assert (await api.post(url, content=body, headers=signed(body))).status_code == 401

    await set_secret(api, tenant_a)
    bad = await api.post(url, content=body, headers=signed(body, "another-secret-0000"))
    assert bad.status_code == 401
    ok = await api.post(url, content=body, headers=signed(body))
    assert ok.status_code == 200 and ok.json() == {"status": "accepted"}
    [(client_id, items)] = queued
    assert client_id == str(tenant_a.client.id) and items[0]["domain"] == "acme.example"

    other = json.dumps({"event": "contacts_revealed", "subjects": []}).encode()
    ignored = await api.post(url, content=other, headers=signed(other))
    assert ignored.json() == {"status": "ignored"} and len(queued) == 1


async def test_a_short_secret_is_refused(api: AsyncClient, tenant_a: SeededTenant) -> None:
    resp = await api.put(
        f"/api/v1/admin/clients/{tenant_a.client.id}/keys/snitcher",
        json={"api_key": "short"},
        headers=(await get_platform()).admin_headers,
    )
    assert resp.status_code == 422


async def test_visitors_become_leads_and_known_leads_are_tagged(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    providers.apollo.people = [
        person(1, company_domain="acme.example"),
        person(2, company_domain="acme.example"),
        person(3, company_domain="acme.example"),
    ]
    async with system_session() as db:
        db.add(
            Lead(
                client_id=tenant_a.client.id,
                first_name="Old",
                company_domain="known.example",
                source=LeadSourceKind.CSV,
                status=LeadStatus.QUALIFIED,
                created_at=datetime(2026, 1, 5, tzinfo=UTC),
            )
        )
        await db.commit()

    run = await handle_visits(
        tenant_a.client.id, parse_visits(payload("acme.example", "known.example")), now=NOW
    )
    assert run.companies == 2 and run.tagged == 1 and len(run.created_ids) == 2

    leads = await leads_of(tenant_a)
    new = leads["apollo:p-1"]
    assert new.status == LeadStatus.NEW
    assert new.signals == [
        {
            "kind": "visit",
            "text": "Visited your website (/pricing)",
            "date": "2026-12-20",
            "url": None,
        }
    ]
    old = next(lead for lead in leads.values() if lead.first_name == "Old")
    assert [s["kind"] for s in old.signals or []] == ["visit"]
    # known.example was searched too (its lead is older than the cooldown).
    assert "people_at:known.example:2" in providers.apollo.calls

    # The same companies again within the cooldown: tagged, never searched (or paid) twice.
    providers.apollo.calls.clear()
    again = await handle_visits(tenant_a.client.id, parse_visits(payload("acme.example")), now=NOW)
    assert again.created_ids == [] and providers.apollo.calls == []
