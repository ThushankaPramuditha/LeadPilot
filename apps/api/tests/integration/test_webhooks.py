"""Milestone 9: webhook intake (secret, dedupe) and processing (reply → stop the other
channel, bounce, unsubscribe), retries, and tenant scoping."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.crypto import hash_webhook_secret
from app.core.db import system_session
from app.models import AuditLog, Integration, Lead, Reply, Suppression, WebhookEvent
from app.models.enums import (
    EmailStatus,
    IntegrationProvider,
    IntegrationStatus,
    LeadStatus,
    SuppressionReason,
)
from app.orchestrator.push import push_client
from app.orchestrator.stop import MAX_EVENT_ATTEMPTS, process_webhook_event
from app.providers.http import ProviderUnavailable
from app.tasks.scheduled import stale_webhook_events
from tests.integration.conftest import FakeProviders, SeededTenant
from tests.integration.test_push_export import approved_lead, connect_sending

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SECRET = "whsec-test-a"


def payload(name: str, **changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return {**data, **changes}


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr("app.api.webhooks.common.enqueue", lambda c, e: calls.append((c, e)))
    return calls


async def with_secrets(t: SeededTenant, secret: str = SECRET) -> None:
    async with system_session() as db:
        await db.execute(
            update(Integration)
            .where(Integration.client_id == t.client.id)
            .values(webhook_secret_hash=hash_webhook_secret(secret))
        )
        await db.commit()


async def sent_lead(t: SeededTenant, providers: FakeProviders, **kwargs: Any) -> UUID:
    """A lead pushed on LinkedIn (day 0) and, after the stagger, on email."""
    lead_id = await approved_lead(t, **kwargs)
    await connect_sending(t)
    await with_secrets(t)
    now = datetime.now(UTC)
    await push_client(t.client.id, now=now - timedelta(days=3))
    await push_client(t.client.id, now=now)
    return lead_id


async def post(
    api: AsyncClient, provider: str, t: SeededTenant, body: dict[str, Any], *, header: bool = True
) -> Any:
    url = f"/webhooks/{provider}/{t.client.id}"
    if header:
        return await api.post(url, json=body, headers={"X-Webhook-Secret": SECRET})
    return await api.post(url, params={"token": SECRET}, json=body)


async def lead_of(lead_id: UUID) -> Lead:
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        return lead


async def event_of(event_id: UUID) -> WebhookEvent:
    async with system_session() as db:
        event = await db.get(WebhookEvent, event_id)
        assert event is not None
        return event


# ---------------------------------------------------------------- intake


async def test_secret_is_required_and_checked(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    await connect_sending(tenant_a)
    await with_secrets(tenant_a)
    url = f"/webhooks/instantly/{tenant_a.client.id}"
    body = payload("instantly/webhook_reply.json")
    assert (await api.post(url, json=body)).status_code == 401
    bad = await api.post(url, json=body, headers={"X-Webhook-Secret": "wrong"})
    assert bad.status_code == 401
    unknown = await api.post(
        f"/webhooks/instantly/{UUID(int=7)}", json=body, headers={"X-Webhook-Secret": SECRET}
    )
    assert unknown.status_code == 401
    assert (await post(api, "instantly", tenant_a, body)).status_code == 200
    not_json = await api.post(
        url,
        content=b"[1, 2]",
        headers={"X-Webhook-Secret": SECRET, "content-type": "application/json"},
    )
    assert not_json.status_code == 400
    assert queued and all(c == tenant_a.client.id for c, _ in queued)


async def test_repeated_delivery_is_stored_once(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    await connect_sending(tenant_a)
    await with_secrets(tenant_a)
    body = payload("heyreach/webhook_reply.json")
    first = await post(api, "heyreach", tenant_a, body, header=False)  # ?token= for HeyReach
    assert first.json() == {"status": "accepted"}
    again = await post(
        api,
        "heyreach",
        tenant_a,
        {**body, "event_type": "every_message_reply_received"},
        header=False,
    )
    assert again.json() == {"status": "duplicate"}
    assert len(queued) == 1
    async with system_session() as db:
        [event] = (await db.scalars(select(WebhookEvent))).all()
        assert (event.provider, event.kind) == (IntegrationProvider.HEYREACH, "reply")


async def test_other_tenants_secret_is_rejected(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
) -> None:
    await connect_sending(tenant_a)
    await connect_sending(tenant_b)
    await with_secrets(tenant_a, "secret-a")
    await with_secrets(tenant_b, "secret-b")
    resp = await api.post(
        f"/webhooks/instantly/{tenant_a.client.id}",
        json=payload("instantly/webhook_reply.json"),
        headers={"X-Webhook-Secret": "secret-b"},
    )
    assert resp.status_code == 401 and queued == []


# ---------------------------------------------------------------- processing


async def receive_and_process(
    api: AsyncClient, provider: str, t: SeededTenant, body: dict[str, Any], queued: list[Any]
) -> UUID:
    resp = await post(api, provider, t, body, header=provider == "instantly")
    assert resp.status_code == 200, resp.text
    client_id, event_id = queued[-1]
    await process_webhook_event(client_id, event_id)
    return UUID(str(event_id))


async def test_linkedin_reply_stops_email_and_marks_replied(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers)
    event_id = await receive_and_process(
        api, "heyreach", tenant_a, payload("heyreach/webhook_reply.json"), queued
    )

    lead = await lead_of(lead_id)
    assert lead.status == LeadStatus.REPLIED and lead.heyreach_member_id == "724131259"
    assert providers.instantly.stops == [("camp-uuid", "ana1@northwind.example", None)]
    assert providers.heyreach.stops == []
    event = await event_of(event_id)
    assert event.processed_at is not None and event.lead_id == lead_id and event.error is None
    async with system_session() as db:
        [reply] = (await db.scalars(select(Reply))).all()
        assert (reply.channel.value, reply.text) == ("linkedin", "Happy to chat next week.")
        actions = (await db.scalars(select(AuditLog.action))).all()
        assert "lead.stopped" in actions

    # Processing again changes nothing and stores no second reply.
    async with system_session() as db:
        row = await db.get(WebhookEvent, event_id)
        assert row is not None
        row.processed_at = None
        await db.commit()
    await process_webhook_event(tenant_a.client.id, event_id)
    async with system_session() as db:
        assert len((await db.scalars(select(Reply))).all()) == 1


async def test_email_reply_stops_linkedin_with_the_member_id(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers)
    async with system_session() as db:
        await db.execute(update(Lead).where(Lead.id == lead_id).values(heyreach_member_id="999"))
        await db.commit()
    await receive_and_process(
        api, "instantly", tenant_a, payload("instantly/webhook_reply.json"), queued
    )
    assert providers.heyreach.stops == [("235", "https://www.linkedin.com/in/ana-1", "999")]
    assert (await lead_of(lead_id)).status == LeadStatus.REPLIED


async def test_failed_stop_is_retried_then_gives_up(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers)
    providers.instantly.stop_error = ProviderUnavailable("instantly", "HTTP 503")
    event_id = await receive_and_process(
        api, "heyreach", tenant_a, payload("heyreach/webhook_reply.json"), queued
    )
    event = await event_of(event_id)
    assert (event.processed_at, event.attempts) == (None, 1) and "503" in (event.error or "")
    assert (await lead_of(lead_id)).status == LeadStatus.REPLIED  # the reply itself is applied

    async with system_session() as db:  # make it look old enough for the safety net
        await db.execute(
            update(WebhookEvent).values(created_at=datetime.now(UTC) - timedelta(minutes=10))
        )
        await db.commit()
    assert await stale_webhook_events() == [(tenant_a.client.id, event_id)]

    for _ in range(MAX_EVENT_ATTEMPTS - 1):
        await process_webhook_event(tenant_a.client.id, event_id)
    event = await event_of(event_id)
    assert event.attempts == MAX_EVENT_ATTEMPTS and event.processed_at is not None
    assert await stale_webhook_events() == []


async def test_csv_sent_channel_is_flagged_for_a_manual_stop(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await approved_lead(tenant_a)
    h = tenant_a.member_headers
    await api.post(
        "/api/v1/exports/approved", json={"channel": "email", "mark_sent": True}, headers=h
    )
    await connect_sending(tenant_a, instantly=False)
    await with_secrets(tenant_a)
    await push_client(tenant_a.client.id)
    await receive_and_process(
        api, "heyreach", tenant_a, payload("heyreach/webhook_reply.json"), queued
    )
    assert providers.instantly.stops == [] and (await lead_of(lead_id)).status == LeadStatus.REPLIED
    async with system_session() as db:
        audit = await db.scalar(select(AuditLog).where(AuditLog.action == "lead.stop_by_hand"))
        assert audit is not None and audit.details["tool"] == "Instantly"


async def test_hard_bounce_closes_an_email_only_lead(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers, linkedin=False)
    await receive_and_process(
        api, "instantly", tenant_a, payload("instantly/webhook_bounce.json"), queued
    )
    lead = await lead_of(lead_id)
    assert (lead.email_status, lead.status) == (EmailStatus.INVALID, LeadStatus.CLOSED)


async def test_bounce_keeps_a_lead_active_on_linkedin(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers)
    await receive_and_process(
        api, "instantly", tenant_a, payload("instantly/webhook_bounce.json"), queued
    )
    lead = await lead_of(lead_id)
    assert (lead.email_status, lead.status) == (EmailStatus.INVALID, LeadStatus.IN_SEQUENCE)
    soft = payload("instantly/webhook_bounce.json", bounce_type="soft", step=2)
    other = await sent_lead_email_status_after(api, tenant_a, soft, queued, lead_id)
    assert other == EmailStatus.INVALID  # unchanged by a soft bounce


async def sent_lead_email_status_after(
    api: AsyncClient, t: SeededTenant, body: dict[str, Any], queued: list[Any], lead_id: UUID
) -> EmailStatus:
    await receive_and_process(api, "instantly", t, body, queued)
    return (await lead_of(lead_id)).email_status


async def test_unsubscribe_suppresses_closes_and_stops_linkedin(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    lead_id = await sent_lead(tenant_a, providers)
    await receive_and_process(
        api, "instantly", tenant_a, payload("instantly/webhook_unsubscribe.json"), queued
    )
    lead = await lead_of(lead_id)
    assert lead.status == LeadStatus.CLOSED and lead.status_reason == "unsubscribed on email"
    assert [s[0] for s in providers.heyreach.stops] == ["235"]
    async with system_session() as db:
        row = await db.scalar(select(Suppression))
        assert row is not None
        assert (row.email, row.reason, row.client_id) == (
            "ana1@northwind.example",
            SuppressionReason.UNSUBSCRIBED,
            tenant_a.client.id,
        )


async def test_event_without_a_lead_is_kept_with_a_note(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    await connect_sending(tenant_a)
    await with_secrets(tenant_a)
    event_id = await receive_and_process(
        api,
        "instantly",
        tenant_a,
        payload("instantly/webhook_reply.json", lead_email="nobody@x.example"),
        queued,
    )
    event = await event_of(event_id)
    assert (event.error, event.lead_id) == ("no matching lead", None)
    assert event.processed_at is not None


async def test_rejected_key_on_stop_marks_integration_invalid(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, queued: list[Any]
) -> None:
    await sent_lead(tenant_a, providers)
    providers.instantly.revoked = True
    event_id = await receive_and_process(
        api, "heyreach", tenant_a, payload("heyreach/webhook_reply.json"), queued
    )
    assert "rejected the API key" in ((await event_of(event_id)).error or "")
    async with system_session() as db:
        status = await db.scalar(
            select(Integration.status).where(Integration.provider == IntegrationProvider.INSTANTLY)
        )
        assert status == IntegrationStatus.INVALID
