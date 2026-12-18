"""Milestone 11: one lead through the whole pipeline, with fake providers and OpenAI.

Apollo → validation → research → writing + QA → review approval → push (LinkedIn, then
email after the stagger) → email reply webhook → LinkedIn stopped → classified
interested → admins alerted → interested report and CSV → dashboard. The live
equivalent, against a pilot client's sandbox campaigns, is in docs/DEVELOPMENT.md (pilot run).
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient

from app.models.enums import EmailStatus, LeadStatus
from app.orchestrator.close import close_finished
from app.orchestrator.push import push_client
from app.orchestrator.stop import process_webhook_event
from app.services.messages import write_for_lead
from app.services.replies import classify, replies_for_event
from app.services.research import research_lead
from app.services.sourcing import run_sourcing
from app.services.validation import validate_leads
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.messages import draft
from tests.integration.conftest import FakeMailer, FakeProviders, SeededTenant
from tests.integration.test_push_export import connect_sending
from tests.integration.test_replies import labelled
from tests.integration.test_research import full_run
from tests.integration.test_sourcing_validation import connect, person
from tests.integration.test_webhooks import lead_of, payload, post, with_secrets

ANA = {
    "first_name": "Ana",
    "last_name": "Perez",
    "company_name": "Northwind",
    "company_domain": "northwind.example",
    "email": "ana@northwind.example",
    "email_status": EmailStatus.VALID,  # Apollo-verified: no paid check
    "linkedin_url": "https://www.linkedin.com/in/ana-perez/",
}


async def test_one_lead_from_sourcing_to_interested_report(
    api: AsyncClient,
    tenant_a: SeededTenant,
    providers: FakeProviders,
    queued: list[Any],
    mailer: FakeMailer,
) -> None:
    cid, h = tenant_a.client.id, tenant_a.admin_headers
    now = datetime.now(UTC)

    # Sourcing and validation.
    await connect(api, tenant_a)
    providers.apollo.people = [person(1, **ANA)]
    sourced = await run_sourcing(cid, limit=5)
    await validate_leads(cid, sourced.created_ids)
    [lead_id] = sourced.created_ids
    assert (await lead_of(lead_id)).status == LeadStatus.QUALIFIED

    # Research, then writing + QA into the review queue (copilot).
    assert (await research_lead(cid, lead_id, llm=full_run().client)).outcome == "researched"
    writer = (
        FakeOpenAI().reply(structured_response(draft())).reply(structured_response({"issues": []}))
    )
    assert (await write_for_lead(cid, lead_id, llm=writer.client)).outcome == "review"
    queue = (await api.get("/api/v1/review", headers=h)).json()
    [item] = queue["items"]
    set_id = item["message_set"]["id"]
    resp = await api.post(f"/api/v1/review/{set_id}/approve", headers=h)
    assert resp.status_code == 200, resp.text
    assert (await lead_of(lead_id)).status == LeadStatus.APPROVED

    # Push: LinkedIn first, email after the stagger.
    await connect_sending(tenant_a)
    await with_secrets(tenant_a)
    await push_client(cid, now=now - timedelta(days=3))
    assert [len(p[2]) for p in providers.heyreach.pushes] == [1]
    assert providers.instantly.pushes == []
    await push_client(cid, now=now)
    assert [len(p[2]) for p in providers.instantly.pushes] == [1]
    assert (await lead_of(lead_id)).status == LeadStatus.IN_SEQUENCE

    # The lead replies by email: LinkedIn is stopped, the reply is classified.
    body = payload("instantly/webhook_reply.json", lead_email="Ana@Northwind.example")
    assert (await post(api, "instantly", tenant_a, body)).status_code == 200
    client_id, event_id = queued[-1]
    await process_webhook_event(client_id, event_id)
    assert providers.heyreach.stops == [("235", "https://www.linkedin.com/in/ana-perez", None)]
    assert (await lead_of(lead_id)).status == LeadStatus.REPLIED
    [reply_id] = await replies_for_event(client_id, event_id)
    run = await classify(cid, reply_id, llm=labelled("interested").client)
    assert (run.outcome, run.label) == ("routed", "interested")
    assert (await lead_of(lead_id)).status == LeadStatus.INTERESTED
    [(to, subject, _)] = mailer.sent
    assert to == ["admin@acme.test"] and subject == "Interested reply: Ana Perez"

    # Report, CSV and dashboard.
    report = (await api.get("/api/v1/reports/interested", headers=h)).json()
    assert [i["lead"]["id"] for i in report["items"]] == [str(lead_id)]
    csv = await api.get("/api/v1/reports/interested.csv", headers=h)
    assert "ana@northwind.example" in csv.content.decode("utf-8-sig")
    summary = (await api.get("/api/v1/dashboard/summary", headers=h)).json()
    assert summary["funnel"]["interested"] == 1
    assert (summary["sourced"], summary["contacted"], summary["replies"]) == (1, 1, 1)
    assert summary["reply_rate"] == 1.0 and float(summary["spend_total"]) >= 0

    # An interested lead is never closed by the sequence job.
    assert (await close_finished(cid, now=now + timedelta(days=90))).closed == 0
