"""Milestone 10: reply classification → lead routing, alerts, review by hand, reports,
dashboard summary, and tenant scoping. OpenAI, SMTP and Slack are fakes."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.db import system_session
from app.models import AuditLog, Client, Integration, Lead, Reply, Suppression
from app.models.enums import IntegrationProvider, IntegrationStatus, LeadStatus
from app.orchestrator.stop import process_webhook_event
from app.providers import factory
from app.providers.factory import encrypt_api_key
from app.providers.http import ProviderUnavailable
from app.services import alerts
from app.services.alerts import alert_interested
from app.services.replies import classify, pending_replies, replies_for_event
from tests.fakes.llm import FakeOpenAI, error_body, structured_response
from tests.integration.conftest import FakeProviders, SeededTenant
from tests.integration.test_webhooks import payload, post, sent_lead

HOOK = "https://hooks.slack.com/services/T000/B000/XXXX"


class FakeMailer:
    def __init__(self, *, configured: bool = True, error: Exception | None = None) -> None:
        self._configured = configured
        self.error = error
        self.sent: list[tuple[list[str], str, str]] = []

    def configured(self) -> bool:
        return self._configured

    async def send(self, to: list[str], subject: str, body: str) -> None:
        if self.error:
            raise self.error
        self.sent.append((to, subject, body))


class FakeSlack:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.error: Exception | None = None

    async def send(self, text: str) -> None:
        if self.error:
            raise self.error
        self.sent.append(text)


@pytest.fixture
def mailer(monkeypatch: pytest.MonkeyPatch) -> FakeMailer:
    fake = FakeMailer()
    monkeypatch.setattr(alerts, "SmtpMailer", lambda: fake)
    return fake


@pytest.fixture
def slack(monkeypatch: pytest.MonkeyPatch) -> FakeSlack:
    fake = FakeSlack()
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.SLACK, lambda url: fake)
    return fake


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr("app.api.webhooks.common.enqueue", lambda c, e: calls.append((c, e)))
    return calls


@pytest.fixture
def alert_queue(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr("app.api.replies._queue_alert", lambda c, r: calls.append((c, r)))
    return calls


def labelled(label: str, confidence: float = 0.92, **changes: Any) -> FakeOpenAI:
    body = {
        "label": label,
        "confidence": confidence,
        "follow_up_date": None,
        "referral": None,
        "summary": f"Summary for {label}.",
    } | changes
    return FakeOpenAI().reply(structured_response(body))


async def connect_slack(t: SeededTenant) -> None:
    async with system_session() as db:
        db.add(
            Integration(
                client_id=t.client.id,
                provider=IntegrationProvider.SLACK,
                api_key_encrypted=encrypt_api_key(t.client.id, IntegrationProvider.SLACK, HOOK),
                status=IntegrationStatus.ACTIVE,
            )
        )
        await db.commit()


async def replied(
    api: AsyncClient,
    t: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    body: dict[str, Any] | None = None,
) -> tuple[UUID, UUID]:
    """A sent lead that replied by email: (lead id, reply id)."""
    lead_id = await sent_lead(t, providers)
    resp = await post(api, "instantly", t, body or payload("instantly/webhook_reply.json"))
    assert resp.status_code == 200, resp.text
    client_id, event_id = queued[-1]
    await process_webhook_event(client_id, event_id)
    [reply_id] = await replies_for_event(client_id, event_id)
    return lead_id, reply_id


async def state(lead_id: UUID, reply_id: UUID) -> tuple[Lead, Reply]:
    async with system_session() as db:
        lead, reply = await db.get(Lead, lead_id), await db.get(Reply, reply_id)
        assert lead is not None and reply is not None
        return lead, reply


async def actions() -> list[str]:
    async with system_session() as db:
        return list(await db.scalars(select(AuditLog.action)))


# ---------------------------------------------------------------- automatic


async def test_interested_reply_moves_the_lead_and_alerts_once(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
    slack: FakeSlack,
) -> None:
    await connect_slack(tenant_a)
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    fake = labelled("interested")
    run = await classify(tenant_a.client.id, reply_id, llm=fake.client)
    assert (run.outcome, run.label) == ("routed", "interested")
    assert "Sounds good, send times." in str(fake.requests[0])
    assert "Congrats on the Series B" in str(fake.requests[0])  # email step 1 replied to

    lead, reply = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.INTERESTED
    assert (reply.classification, reply.classified_by) == ("interested", "system:classifier")
    assert not reply.needs_review and reply.alerted_at is not None
    [(to, subject, body)] = mailer.sent
    assert to == ["admin@acme.test"]  # admins only, not the client_user
    assert subject == "Interested reply: Ana Perez1"
    assert "Sounds good, send times." not in body and f"/leads/{lead_id}" in body
    assert len(slack.sent) == 1
    assert "reply.alerted" in await actions()

    # Neither classification nor the alert repeats.
    again = await classify(tenant_a.client.id, reply_id, llm=FakeOpenAI().client)
    assert again.outcome == "skipped"
    assert (await alert_interested(tenant_a.client.id, reply_id)).outcome == "skipped"
    assert len(mailer.sent) == 1 and len(slack.sent) == 1


async def test_low_confidence_goes_to_review_without_moving_the_lead(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
    alert_queue: list[Any],
) -> None:
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    run = await classify(tenant_a.client.id, reply_id, llm=labelled("interested", 0.3).client)
    assert run.outcome == "review"
    lead, reply = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.REPLIED
    assert reply.needs_review and reply.classification == "interested"
    assert mailer.sent == []

    # The review list shows it; a person confirms, and the lead moves.
    h = tenant_a.member_headers
    listed = (await api.get("/api/v1/replies?needs_review=true", headers=h)).json()
    assert [i["reply"]["id"] for i in listed["items"]] == [str(reply_id)]
    assert listed["items"][0]["lead"]["id"] == str(lead_id)
    resp = await api.put(
        f"/api/v1/replies/{reply_id}/classification", json={"label": "interested"}, headers=h
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert not out["needs_review"] and out["classified_by"] == f"user:{tenant_a.member.id}"
    assert out["summary"] == "Summary for interested."  # kept when none is given
    lead, _ = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.INTERESTED
    assert alert_queue == [(tenant_a.client.id, reply_id)]
    assert "reply.classified" in await actions()
    assert (await api.get("/api/v1/replies?needs_review=true", headers=h)).json()["total"] == 0


async def test_unsubscribe_is_applied_even_at_low_confidence(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
) -> None:
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    run = await classify(tenant_a.client.id, reply_id, llm=labelled("unsubscribe", 0.4).client)
    assert run.outcome == "review"
    lead, reply = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.CLOSED and reply.needs_review
    async with system_session() as db:
        rows = (await db.scalars(select(Suppression))).all()
    assert {(r.email, r.linkedin_url) for r in rows} == {
        ("ana1@northwind.example", None),
        (None, "https://www.linkedin.com/in/ana-1"),
    }


@pytest.mark.parametrize(
    ("label", "status", "review"),
    [
        ("not_now", LeadStatus.NOT_NOW, False),
        ("not_interested", LeadStatus.CLOSED, False),
        ("out_of_office", LeadStatus.REPLIED, True),
        ("referral", LeadStatus.REPLIED, True),
    ],
)
async def test_routing_by_label(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
    label: str,
    status: LeadStatus,
    review: bool,
) -> None:
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    fake = labelled(
        label,
        follow_up_date="2027-03-01",
        referral={"name": "Bo Li", "email": "bo@northwind.example", "title": "CRO"},
    )
    await classify(tenant_a.client.id, reply_id, llm=fake.client)
    lead, reply = await state(lead_id, reply_id)
    assert (lead.status, reply.needs_review) == (status, review)
    assert (reply.referral is not None) == (label == "referral")
    assert reply.follow_up_date is not None
    assert mailer.sent == []


async def test_budget_reached_and_failures_go_to_review_and_are_retried(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
) -> None:
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    async with system_session() as db:
        await db.execute(
            update(Client).where(Client.id == tenant_a.client.id).values(monthly_budget_usd=0)
        )
        await db.commit()
    run = await classify(tenant_a.client.id, reply_id, llm=FakeOpenAI().client)  # no call
    assert (run.outcome, run.detail) == ("review", "monthly budget reached")
    _, reply = await state(lead_id, reply_id)
    assert reply.needs_review and reply.classification is None

    async with system_session() as db:
        await db.execute(
            update(Client).where(Client.id == tenant_a.client.id).values(monthly_budget_usd=None)
        )
        await db.commit()
    broken = FakeOpenAI().reply(error_body("bad", type_="invalid_request_error"), 400)
    run = await classify(tenant_a.client.id, reply_id, llm=broken.client)
    assert run.outcome == "failed"

    later = datetime.now(UTC) + timedelta(minutes=5)
    to_classify, _ = await pending_replies(later)
    assert to_classify == [(tenant_a.client.id, reply_id)]
    run = await classify(tenant_a.client.id, reply_id, llm=labelled("not_interested").client)
    assert run.outcome == "routed"
    lead, reply = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.CLOSED and not reply.needs_review
    assert await pending_replies(later) == ([], [])


async def test_alert_that_fails_everywhere_is_retried(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
    slack: FakeSlack,
) -> None:
    await connect_slack(tenant_a)
    mailer.error = ProviderUnavailable("smtp", "down")
    slack.error = ProviderUnavailable("slack", "down")
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    await classify(tenant_a.client.id, reply_id, llm=labelled("interested").client)
    _, reply = await state(lead_id, reply_id)
    assert reply.alerted_at is None

    later = datetime.now(UTC) + timedelta(minutes=5)
    assert (await pending_replies(later))[1] == [(tenant_a.client.id, reply_id)]
    mailer.error = None
    run = await alert_interested(tenant_a.client.id, reply_id)
    assert (run.outcome, run.sent, run.failed) == ("sent", ["email"], ["slack"])
    assert (await pending_replies(later))[1] == []


async def test_no_alert_channel_is_not_an_error(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(alerts, "SmtpMailer", lambda: FakeMailer(configured=False))
    lead_id, reply_id = await replied(api, tenant_a, providers, queued)
    await classify(tenant_a.client.id, reply_id, llm=labelled("interested", 0.99).client)
    _, reply = await state(lead_id, reply_id)
    assert reply.alerted_at is not None  # nothing to retry


# ---------------------------------------------------------------- reports


async def test_interested_report_csv_and_dashboard(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
) -> None:
    lead_id, reply_id = await replied(
        api,
        tenant_a,
        providers,
        queued,
        payload("instantly/webhook_reply.json", reply_text='=HYPERLINK("x") yes please'),
    )
    await classify(tenant_a.client.id, reply_id, llm=labelled("interested").client)
    h = tenant_a.member_headers

    report = (await api.get("/api/v1/reports/interested", headers=h)).json()
    assert report["total"] == 1
    [item] = report["items"]
    assert item["lead"]["id"] == str(lead_id) and item["reply"]["id"] == str(reply_id)

    csv = await api.get("/api/v1/reports/interested.csv", headers=h)
    assert csv.status_code == 200 and csv.headers["x-lead-count"] == "1"
    text = csv.content.decode("utf-8-sig")
    header, row = text.splitlines()[:2]
    assert header.startswith("first_name,last_name,title")
    assert "ana1@northwind.example" in row and "'=HYPERLINK" in row
    assert "leads.exported" in await actions()

    summary = (await api.get("/api/v1/dashboard/summary", headers=h)).json()
    assert summary["funnel"]["interested"] == 1 and summary["funnel"]["new"] == 0
    assert (summary["sourced"], summary["contacted"], summary["replies"]) == (1, 1, 1)
    assert summary["interested"] == 1 and summary["reply_rate"] == 1.0
    assert Decimal(summary["spend_total"]) >= 0 and summary["budget"] is None
    assert summary["unsent"] == {"linkedin": 0, "email": 0}
    assert summary["replies_to_review"] == 0

    # Another tenant sees none of it and cannot classify the reply.
    hb = tenant_b.member_headers
    assert (await api.get("/api/v1/reports/interested", headers=hb)).json()["total"] == 0
    assert (await api.get("/api/v1/replies", headers=hb)).json()["total"] == 0
    other = (await api.get("/api/v1/dashboard/summary", headers=hb)).json()
    assert other["funnel"]["interested"] == 0 and other["replies"] == 0
    resp = await api.put(
        f"/api/v1/replies/{reply_id}/classification", json={"label": "unsubscribe"}, headers=hb
    )
    assert resp.status_code == 404
    lead, _ = await state(lead_id, reply_id)
    assert lead.status == LeadStatus.INTERESTED
