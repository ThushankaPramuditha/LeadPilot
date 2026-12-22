"""Beat jobs (§10.4).

run_sourcing, validate_new_leads, research_qualified_leads, push_due_leads,
close_finished_sequences, process_stale_webhook_events, classify_pending_replies,
check_budgets.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import distinct, select

from app.core.db import system_session
from app.models.client import Client
from app.models.enums import IntegrationProvider, LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.webhook_event import WebhookEvent
from app.orchestrator.close import clients_in_sequence, close_finished
from app.orchestrator.stop import MAX_EVENT_ATTEMPTS
from app.services import credentials
from app.services.budget import check_budget, clients_with_budgets
from app.services.messages import leads_awaiting_messages
from app.services.replies import pending_replies
from app.services.research import leads_awaiting_research
from app.tasks import run
from app.tasks.classifier import classify_reply, send_alert
from app.tasks.push import push_client
from app.tasks.research import research_lead
from app.tasks.sourcing import source_client
from app.tasks.validation import validate_client
from app.tasks.webhooks import process_webhook_event
from app.tasks.writing import write_messages
from app.worker import celery_app


async def clients_to_source() -> list[UUID]:
    """Started clients with a daily quota and a working search key (Apollo or Loopster):
    their own, or the platform's (cross-tenant: system session)."""
    async with system_session() as db:
        ids = list(
            await db.scalars(
                select(Client.id).where(Client.daily_lead_quota > 0, Client.started_at.is_not(None))
            )
        )
        return [
            client_id
            for client_id in ids
            if await credentials.resolve_active(db, client_id, IntegrationProvider.APOLLO)
            or await credentials.resolve_active(db, client_id, IntegrationProvider.LOOPSTER)
        ]


async def clients_with_new_leads() -> list[UUID]:
    async with system_session() as db:
        rows = await db.scalars(
            select(distinct(Lead.client_id)).where(Lead.status == LeadStatus.NEW)
        )
        return list(rows)


@celery_app.task(name="app.tasks.scheduled.run_sourcing")
def run_sourcing() -> int:
    ids = run(clients_to_source())
    for client_id in ids:
        source_client.delay(str(client_id))
    return len(ids)


@celery_app.task(name="app.tasks.scheduled.validate_new_leads")
def validate_new_leads() -> int:
    """Safety net: CSV uploads and leads deferred earlier (verifier down, no credits)."""
    ids = run(clients_with_new_leads())
    for client_id in ids:
        validate_client.delay(str(client_id))
    return len(ids)


async def clients_with_qualified_leads() -> list[UUID]:
    async with system_session() as db:
        rows = await db.scalars(
            select(distinct(Lead.client_id)).where(Lead.status == LeadStatus.QUALIFIED)
        )
        return list(rows)


@celery_app.task(name="app.tasks.scheduled.research_qualified_leads")
def research_qualified_leads() -> int:
    """Safety net: qualified leads whose research or writing failed or was never queued."""
    queued = 0
    idle = timedelta(minutes=30)
    for client_id in run(clients_with_qualified_leads()):
        for lead_id in run(leads_awaiting_research(client_id, idle_for=idle)):
            research_lead.delay(str(client_id), str(lead_id))
            queued += 1
        for lead_id in run(leads_awaiting_messages(client_id, idle_for=idle)):
            write_messages.delay(str(client_id), str(lead_id))
            queued += 1
    return queued


async def clients_with_unsent_leads() -> list[UUID]:
    """Clients with approved, unsent message sets and a working sending key (their own or
    the platform's). Whether a campaign is mapped is checked by the push itself."""
    async with system_session() as db:
        ids = list(
            await db.scalars(
                select(MessageSet.client_id)
                .distinct()
                .where(
                    MessageSet.approved_at.is_not(None),
                    (MessageSet.pushed_linkedin_at.is_(None))
                    | (MessageSet.pushed_email_at.is_(None)),
                )
            )
        )
        out = []
        for client_id in ids:
            for provider in (IntegrationProvider.HEYREACH, IntegrationProvider.INSTANTLY):
                if await credentials.resolve_active(db, client_id, provider):
                    out.append(client_id)
                    break
        return out


@celery_app.task(name="app.tasks.scheduled.push_due_leads")
def push_due_leads() -> int:
    """First pushes (copilot approvals), staggered email and retries after backoff."""
    ids = run(clients_with_unsent_leads())
    for client_id in ids:
        push_client.delay(str(client_id))
    return len(ids)


async def stale_webhook_events(
    older_than: timedelta = timedelta(minutes=2),
) -> list[tuple[UUID, UUID]]:
    """Unprocessed events past their first attempt (cross-tenant: system session)."""
    async with system_session() as db:
        rows = await db.execute(
            select(WebhookEvent.client_id, WebhookEvent.id)
            .where(
                WebhookEvent.processed_at.is_(None),
                WebhookEvent.attempts < MAX_EVENT_ATTEMPTS,
                WebhookEvent.created_at < datetime.now(UTC) - older_than,
            )
            .order_by(WebhookEvent.created_at)
            .limit(500)
        )
        return [(c, e) for c, e in rows]


@celery_app.task(name="app.tasks.scheduled.process_stale_webhook_events")
def process_stale_webhook_events() -> int:
    """Safety net: events whose task never ran, and retries after a failed stop."""
    events = run(stale_webhook_events())
    for client_id, event_id in events:
        process_webhook_event.delay(str(client_id), str(event_id))
    return len(events)


@celery_app.task(name="app.tasks.scheduled.classify_pending_replies")
def classify_pending_replies() -> int:
    """Safety net: replies never classified (or failed), and interested alerts not sent."""
    to_classify, to_alert = run(pending_replies())
    for client_id, reply_id in to_classify:
        classify_reply.delay(str(client_id), str(reply_id))
    for client_id, reply_id in to_alert:
        send_alert.delay(str(client_id), str(reply_id))
    return len(to_classify) + len(to_alert)


@celery_app.task(name="app.tasks.scheduled.close_finished_sequences")
def close_finished_sequences() -> int:
    """Close `in_sequence` leads whose sequences ended with no reply (ORC-05)."""
    closed = 0
    for client_id in run(clients_in_sequence()):
        closed += run(close_finished(client_id)).closed
    return closed


@celery_app.task(name="app.tasks.scheduled.check_budgets")
def check_budgets() -> int:
    """Alert client admins at 80% and 100% of the monthly budget (NFR-07)."""
    alerted = 0
    for client_id in run(clients_with_budgets()):
        if run(check_budget(client_id)).outcome in ("sent", "no_channel"):
            alerted += 1
    return alerted
