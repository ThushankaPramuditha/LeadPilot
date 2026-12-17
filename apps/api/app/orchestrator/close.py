"""Close `in_sequence` leads whose sequences ended with no reply (ORC-05, §10.4).

A channel the lead was sent on is *finished* when either

- the tool said so: a ``campaign_completed`` webhook event matched to this lead from
  that channel's tool, or
- ``LINKEDIN_SEQUENCE_DAYS`` / ``EMAIL_SEQUENCE_DAYS`` have passed since the push (the
  sequence's length plus a buffer; HeyReach sends no per-lead completion event).

A lead is closed when every channel it was sent on is finished **and** no channel is
still waiting to be sent (approved, with the variables and identity for it, and push
attempts left). A reply moves the lead to `replied` first, so a lead that answered is
never closed here.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import distinct, select
from sqlalchemy.dialects.postgresql import distinct_on

from app.agents.writing import CHANNEL_VARIABLES
from app.config import get_settings
from app.core.db import client_session, system_session
from app.models.enums import Channel, EmailStatus, IntegrationProvider, LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.webhook_event import WebhookEvent
from app.services.lead_status import transition
from app.services.sending import MAX_PUSH_ATTEMPTS

log = logging.getLogger(__name__)

ACTOR = "system:sequences"
BATCH = 500
PROVIDER_CHANNEL = {
    IntegrationProvider.HEYREACH: Channel.LINKEDIN,
    IntegrationProvider.INSTANTLY: Channel.EMAIL,
}


@dataclass
class CloseRun:
    checked: int = 0
    closed: int = 0


def _sent_at(message_set: MessageSet, channel: Channel) -> datetime | None:
    if channel == Channel.LINKEDIN:
        return message_set.pushed_linkedin_at
    return message_set.pushed_email_at


def _can_send(lead: Lead, channel: Channel) -> bool:
    if channel == Channel.LINKEDIN:
        return lead.linkedin_url is not None
    return lead.email is not None and lead.email_status != EmailStatus.INVALID


def finished(
    lead: Lead,
    message_set: MessageSet,
    completed: set[Channel],
    now: datetime,
) -> bool:
    """Whether the lead's sequences have all ended (see the module docstring)."""
    settings = get_settings()
    days = {
        Channel.LINKEDIN: settings.linkedin_sequence_days,
        Channel.EMAIL: settings.email_sequence_days,
    }
    sent_any = False
    for channel in Channel:
        sent_at = _sent_at(message_set, channel)
        if sent_at is None:
            waiting = (
                CHANNEL_VARIABLES[channel][0] in message_set.variables
                and _can_send(lead, channel)
                and message_set.push_attempts < MAX_PUSH_ATTEMPTS
            )
            if waiting:
                return False
            continue
        sent_any = True
        if channel not in completed and sent_at + timedelta(days=days[channel]) > now:
            return False
    return sent_any


async def close_finished(client_id: UUID, *, now: datetime | None = None) -> CloseRun:
    now = now or datetime.now(UTC)
    run = CloseRun()
    async with client_session(client_id) as db:
        latest = (
            select(MessageSet.lead_id, MessageSet.id)
            .where(MessageSet.client_id == client_id)
            .order_by(MessageSet.lead_id, MessageSet.version.desc())
            .ext(distinct_on(MessageSet.lead_id))
            .subquery()
        )
        rows = (
            await db.execute(
                select(Lead, MessageSet)
                .join(latest, latest.c.lead_id == Lead.id)
                .join(MessageSet, MessageSet.id == latest.c.id)
                .where(Lead.client_id == client_id, Lead.status == LeadStatus.IN_SEQUENCE)
                .order_by(Lead.updated_at)
                .limit(BATCH)
            )
        ).all()
        if not rows:
            return run
        events = await db.execute(
            select(WebhookEvent.lead_id, WebhookEvent.provider).where(
                WebhookEvent.client_id == client_id,
                WebhookEvent.kind == "campaign_completed",
                WebhookEvent.lead_id.in_([lead.id for lead, _ in rows]),
            )
        )
        completed: dict[UUID, set[Channel]] = {}
        for lead_id, provider in events:
            if provider in PROVIDER_CHANNEL and lead_id is not None:
                completed.setdefault(lead_id, set()).add(PROVIDER_CHANNEL[provider])

        for lead, message_set in rows:
            run.checked += 1
            if finished(lead, message_set, completed.get(lead.id, set()), now):
                await transition(db, lead, LeadStatus.CLOSED, "sequence finished, no reply", ACTOR)
                run.closed += 1
        await db.commit()
    if run.closed:
        log.info("closed finished sequences client=%s closed=%d", client_id, run.closed)
    return run


async def clients_in_sequence() -> list[UUID]:
    async with system_session() as db:
        rows = await db.scalars(
            select(distinct(Lead.client_id)).where(Lead.status == LeadStatus.IN_SEQUENCE)
        )
        return list(rows)
