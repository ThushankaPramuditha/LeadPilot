"""Milestone 11: closing finished sequences, budget alerts, platform-admin health and
costs, readiness. Providers, SMTP and Slack are fakes."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.db import system_session
from app.models import AuditLog, Client, Integration, Lead, MessageSet, User, WebhookEvent
from app.models.cost_record import CostRecord
from app.models.enums import (
    CostKind,
    IntegrationProvider,
    IntegrationStatus,
    LeadStatus,
    UserRole,
)
from app.orchestrator.close import close_finished
from app.providers.http import ProviderUnavailable
from app.services.budget import check_budget
from app.services.sending import MAX_PUSH_ATTEMPTS
from tests.integration.conftest import FakeMailer, FakeSlack, SeededTenant
from tests.integration.test_push_export import approved_lead
from tests.integration.test_replies import connect_slack
from tests.jwt_helpers import make_token

NOW = datetime.now(UTC)


# ---------------------------------------------------------------- finished sequences


async def in_sequence(
    t: SeededTenant,
    n: int,
    *,
    linkedin_days_ago: float | None = None,
    email_days_ago: float | None = None,
    **lead_kwargs: Any,
) -> UUID:
    lead_id = await approved_lead(t, n, **lead_kwargs)
    async with system_session() as db:
        await db.execute(
            update(Lead).where(Lead.id == lead_id).values(status=LeadStatus.IN_SEQUENCE)
        )
        await db.execute(
            update(MessageSet)
            .where(MessageSet.lead_id == lead_id)
            .values(
                pushed_linkedin_at=(
                    NOW - timedelta(days=linkedin_days_ago)
                    if linkedin_days_ago is not None
                    else None
                ),
                pushed_linkedin_via="heyreach" if linkedin_days_ago is not None else None,
                pushed_email_at=(
                    NOW - timedelta(days=email_days_ago) if email_days_ago is not None else None
                ),
                pushed_email_via="instantly" if email_days_ago is not None else None,
            )
        )
        await db.commit()
    return lead_id


async def status_of(lead_id: UUID) -> LeadStatus:
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        return lead.status


async def test_finished_sequences_are_closed(tenant_a: SeededTenant) -> None:
    done = await in_sequence(tenant_a, 1, linkedin_days_ago=40, email_days_ago=38)
    email_running = await in_sequence(tenant_a, 2, linkedin_days_ago=40, email_days_ago=5)
    email_waiting = await in_sequence(tenant_a, 3, linkedin_days_ago=40)  # not pushed yet
    linkedin_only = await in_sequence(tenant_a, 4, linkedin_days_ago=31, email=False)
    gave_up = await in_sequence(tenant_a, 5, linkedin_days_ago=40)
    completed = await in_sequence(tenant_a, 6, email_days_ago=3, linkedin=False)
    async with system_session() as db:
        await db.execute(
            update(MessageSet)
            .where(MessageSet.lead_id == gave_up)
            .values(push_attempts=MAX_PUSH_ATTEMPTS, push_error="boom")
        )
        db.add(
            WebhookEvent(
                client_id=tenant_a.client.id,
                provider=IntegrationProvider.INSTANTLY,
                event_type="campaign_completed",
                kind="campaign_completed",
                dedupe_key="done-6",
                payload={},
                lead_id=completed,
                processed_at=NOW,
            )
        )
        await db.commit()

    run = await close_finished(tenant_a.client.id, now=NOW)
    assert (run.checked, run.closed) == (6, 4)
    assert await status_of(done) == LeadStatus.CLOSED
    assert await status_of(linkedin_only) == LeadStatus.CLOSED
    assert await status_of(gave_up) == LeadStatus.CLOSED  # the email will never go
    assert await status_of(completed) == LeadStatus.CLOSED  # the tool said so
    assert await status_of(email_running) == LeadStatus.IN_SEQUENCE
    assert await status_of(email_waiting) == LeadStatus.IN_SEQUENCE

    # Idempotent, and scoped to the client.
    assert (await close_finished(tenant_a.client.id, now=NOW)).closed == 0


# ---------------------------------------------------------------- budget alerts


async def spend(t: SeededTenant, usd: str, at: datetime = NOW) -> None:
    async with system_session() as db:
        db.add(
            CostRecord(
                client_id=t.client.id,
                kind=CostKind.LLM_TOKENS,
                quantity=1000,
                cost_usd=Decimal(usd),
                model="gpt-5.4",
                created_at=at,
            )
        )
        await db.commit()


async def set_budget(t: SeededTenant, usd: str | None) -> None:
    async with system_session() as db:
        await db.execute(
            update(Client)
            .where(Client.id == t.client.id)
            .values(monthly_budget_usd=Decimal(usd) if usd else None)
        )
        await db.commit()


async def budget_alerts() -> list[dict[str, Any]]:
    async with system_session() as db:
        rows = await db.scalars(
            select(AuditLog.details)
            .where(AuditLog.action == "client.budget_alert")
            .order_by(AuditLog.created_at)
        )
        return [dict(r) for r in rows]


async def test_budget_alerts_once_per_level_per_month(
    tenant_a: SeededTenant, mailer: FakeMailer, slack: FakeSlack
) -> None:
    cid = tenant_a.client.id
    assert (await check_budget(cid, now=NOW)).outcome == "no_budget"
    await set_budget(tenant_a, "10")
    await connect_slack(tenant_a)
    await spend(tenant_a, "7.5")
    assert (await check_budget(cid, now=NOW)).outcome == "ok"

    await spend(tenant_a, "1")  # 85%
    run = await check_budget(cid, now=NOW)
    assert (run.outcome, run.level) == ("sent", "warning")
    [(to, subject, body)] = mailer.sent
    assert to == ["admin@acme.test"] and "85%" in subject and "$8.50 of $10.00" in body
    assert len(slack.sent) == 1
    assert (await check_budget(cid, now=NOW)).outcome == "already_sent"

    await spend(tenant_a, "2")  # 105%
    run = await check_budget(cid, now=NOW)
    assert (run.outcome, run.level) == ("sent", "reached")
    assert "reached its monthly budget" in mailer.sent[-1][1]
    assert (await check_budget(cid, now=NOW)).outcome == "already_sent"
    assert [a["level"] for a in await budget_alerts()] == ["warning", "reached"]

    # Next month starts from zero spend and a fresh set of alerts.
    next_month = (NOW.replace(day=1) + timedelta(days=32)).replace(day=2)
    assert (await check_budget(cid, now=next_month)).outcome == "ok"


async def test_budget_alert_retried_when_every_channel_fails(
    tenant_a: SeededTenant, mailer: FakeMailer
) -> None:
    await set_budget(tenant_a, "1")
    await spend(tenant_a, "1")
    mailer.error = ProviderUnavailable("smtp", "down")
    assert (await check_budget(tenant_a.client.id, now=NOW)).outcome == "failed"
    assert await budget_alerts() == []
    mailer.error = None
    assert (await check_budget(tenant_a.client.id, now=NOW)).outcome == "sent"
    assert len(await budget_alerts()) == 1


# ---------------------------------------------------------------- platform admin


async def platform_admin(t: SeededTenant) -> dict[str, str]:
    async with system_session() as db:
        user = User(
            client_id=t.client.id,
            email="ops@leadpilot.test",
            role=UserRole.PLATFORM_ADMIN,
            auth_provider_id="auth|ops",
        )
        db.add(user)
        await db.commit()
        return {"Authorization": f"Bearer {make_token(str(user.id))}"}


async def test_admin_views_cover_every_client_and_need_platform_admin(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    for headers in (tenant_a.admin_headers, tenant_a.member_headers):
        assert (await api.get("/api/v1/admin/clients", headers=headers)).status_code == 403
        assert (await api.get("/api/v1/admin/costs", headers=headers)).status_code == 403

    stuck = await in_sequence(tenant_b, 1, linkedin_days_ago=1)
    async with system_session() as db:
        await db.execute(
            update(MessageSet)
            .where(MessageSet.lead_id == stuck)
            .values(push_attempts=MAX_PUSH_ATTEMPTS, push_error="Instantly said no")
        )
        db.add(
            Integration(
                client_id=tenant_b.client.id,
                provider=IntegrationProvider.INSTANTLY,
                api_key_encrypted="x",
                status=IntegrationStatus.INVALID,
            )
        )
        await db.commit()
    await set_budget(tenant_a, "5")
    await spend(tenant_a, "6")
    await spend(tenant_b, "1.25")
    await spend(tenant_b, "100", at=NOW - timedelta(days=40))  # another month

    h = await platform_admin(tenant_a)
    resp = await api.get("/api/v1/admin/clients", headers=h)
    assert resp.status_code == 200, resp.text
    health = {c["name"]: c for c in resp.json()}
    assert set(health) == {"Acme", "Globex"}
    assert health["Acme"]["problems"] == ["monthly budget reached"]
    assert Decimal(health["Acme"]["spend_month"]) == Decimal("6")
    globex = health["Globex"]
    assert globex["leads"] == {"in_sequence": 1}
    assert globex["integrations"] == {"instantly": "invalid"}
    assert globex["pushes_given_up"] == 1
    assert globex["problems"] == ["key rejected: instantly", "1 push(es) gave up"]

    costs = (await api.get("/api/v1/admin/costs", headers=h)).json()
    assert costs["month"] == NOW.strftime("%Y-%m")
    assert [c["name"] for c in costs["clients"]] == ["Acme", "Globex"]
    assert Decimal(costs["total"]) == Decimal("7.25")
    assert (await api.get("/api/v1/admin/costs?month=2026-13", headers=h)).status_code == 422


async def test_readiness_reports_the_database(api: AsyncClient) -> None:
    resp = await api.get("/health/ready")
    body = resp.json()
    assert body["database"] == "ok"
    assert resp.status_code == (200 if body["redis"] == "ok" else 503)
    assert set(body) == {"status", "database", "redis"}
