"""Process a stored webhook event and stop the other channel (WHK-04–06).

Three phases, like the push:

1. Lock the event (``SKIP LOCKED``) and apply it to the lead
   (``services.webhook_processing``). With no stop to make, it is done here.
2. Stop the lead on the other channel with the provider, outside any transaction.
   Target: within 5 minutes of the reply (WHK-05); the task runs at once and
   ``process_stale_webhook_events`` retries every 5 minutes.
3. Record: done, or the error and one more attempt. After MAX_EVENT_ATTEMPTS the
   event is closed with its error and an alert is logged. A rejected key marks the
   integration `invalid`.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from app.core import audit
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.enums import Channel, IntegrationStatus
from app.models.integration import Integration
from app.models.webhook_event import WebhookEvent
from app.providers import factory
from app.providers.http import ProviderAuthError, ProviderError
from app.services.sending import PROVIDER_LABEL
from app.services.webhook_processing import StopRequest, apply_event

log = logging.getLogger(__name__)

MAX_EVENT_ATTEMPTS = 5


@dataclass
class EventRun:
    event_id: UUID
    outcome: str  # done | retry | failed | skipped | no_lead
    error: str | None = None


async def _stop(client_id: UUID, stop: StopRequest) -> str | None:
    """Make one stop; the error text, or None when it worked."""
    label = PROVIDER_LABEL[stop.provider]
    async with client_session(client_id) as db:
        integration = await db.scalar(
            select(Integration).where(
                Integration.client_id == client_id, Integration.provider == stop.provider
            )
        )
        mapping = await db.scalar(
            select(CampaignMapping).where(
                CampaignMapping.client_id == client_id, CampaignMapping.channel == stop.channel
            )
        )
    if integration is None or integration.status != IntegrationStatus.ACTIVE:
        return f"{label} is not connected: stop this lead in {label} by hand"
    campaign = stop.campaign_id or (mapping.external_campaign_id if mapping else None)
    if campaign is None:
        return f"No {label} campaign known for this lead"
    try:
        if stop.channel == Channel.LINKEDIN:
            if not stop.linkedin_url:
                return "The lead has no LinkedIn URL"
            await factory.linkedin_sender_for(integration).stop_lead(
                campaign, stop.linkedin_url, stop.member_id
            )
        else:
            if not stop.email:
                return "The lead has no email"
            await factory.email_sender_for(integration).stop_lead(campaign, stop.email)
    except ProviderAuthError:
        async with client_session(client_id) as db:
            row = await db.get(Integration, integration.id)
            if row is not None:
                row.status = IntegrationStatus.INVALID
                await db.commit()
        return f"{label} rejected the API key"
    except ProviderError as exc:
        return str(exc)[:300]
    return None


async def _record(client_id: UUID, event_id: UUID, errors: list[str], now: datetime) -> EventRun:
    async with client_session(client_id) as db:
        event = await db.get(WebhookEvent, event_id, with_for_update=True)
        assert event is not None
        if not errors:
            event.processed_at, event.error = now, None
            await db.commit()
            return EventRun(event_id, "done")
        event.attempts += 1
        event.error = "; ".join(errors)[:500]
        outcome = "retry"
        if event.attempts >= MAX_EVENT_ATTEMPTS:
            event.processed_at = now
            outcome = "failed"
            log.error(
                "ALERT webhook event gave up client=%s event=%s after %d attempts: %s",
                client_id,
                event_id,
                event.attempts,
                event.error,
            )
        await db.commit()
        return EventRun(event_id, outcome, event.error)


async def process_webhook_event(
    client_id: UUID, event_id: UUID, *, now: datetime | None = None
) -> EventRun:
    now = now or datetime.now(UTC)

    # 1. apply
    try:
        async with client_session(client_id) as db:
            event = await db.scalar(
                select(WebhookEvent)
                .where(WebhookEvent.id == event_id, WebhookEvent.client_id == client_id)
                .with_for_update(skip_locked=True)
            )
            if event is None or event.processed_at is not None:
                return EventRun(event_id, "skipped")
            applied = await apply_event(db, event, now)
            if applied.lead is None:
                event.processed_at, event.error = now, "no matching lead"
                await db.commit()
                return EventRun(event_id, "no_lead")
            if not applied.stops:
                event.processed_at, event.error = now, None
            lead_id = applied.lead.id
            await db.commit()
    except Exception as exc:  # a bad payload or a bug: count it, never loop silently
        log.exception("webhook event failed client=%s event=%s", client_id, event_id)
        return await _record(client_id, event_id, [f"processing error: {type(exc).__name__}"], now)

    if not applied.stops:
        return EventRun(event_id, "done")

    # 2. stop the other channel
    errors = []
    for stop in applied.stops:
        error = await _stop(client_id, stop)
        if error:
            errors.append(f"{stop.channel.value}: {error}")
            continue
        async with client_session(client_id) as db:
            audit.record(
                db,
                TenantContext.system(client_id),
                "lead.stopped",
                target_type="lead",
                target_id=lead_id,
                details={"channel": stop.channel.value, "event": str(event_id)},
            )
            await db.commit()

    # 3. record
    return await _record(client_id, event_id, errors, now)
