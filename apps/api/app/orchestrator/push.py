"""Push approved leads to HeyReach (LinkedIn) and Instantly (email) (ORC-01–06, §10.3).

Per client and channel, in batches of PUSH_BATCH_SIZE:

1. Claim: lock the due message sets (``FOR UPDATE SKIP LOCKED``), re-check
   suppression (CMP-04: suppressed leads are rejected / closed instead), set a claim
   lease and commit. Two workers never push the same set at once.
2. Push the batch outside any transaction.
3. Record: success stamps ``pushed_<channel>_at`` and moves the lead to `in_sequence`;
   a failure counts an attempt and schedules a retry with backoff (the same job is
   the retry job, ORC-06). After MAX_PUSH_ATTEMPTS the set stops and an alert is
   logged. A rejected key marks the integration `invalid` and pauses the channel.

A channel whose tool is not connected or has no mapped campaign is skipped: its leads
stay `approved` until it is set up (or they are handed off by CSV).
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.enums import Channel, IntegrationStatus
from app.models.integration import Integration
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.orchestrator.stagger import email_due
from app.providers import factory
from app.providers.base import OutboundLead, PushResult
from app.providers.http import ProviderAuthError, ProviderError
from app.services.sending import (
    CHANNEL_PROVIDER,
    MAX_PUSH_ATTEMPTS,
    PROVIDER_LABEL,
    ChannelSetup,
    channel_setups,
    channel_variables,
    mark_sent,
    pending,
    stop_suppressed,
    suppression_for,
)

log = logging.getLogger(__name__)

ACTOR = "system:orchestrator"
CLAIM = timedelta(minutes=15)
MAX_BATCHES = 50  # per channel per run; the next run continues


def backoff(attempts: int) -> timedelta:
    """15 min, 30 min, 1 h, 2 h … capped at 12 h."""
    return min(timedelta(minutes=15) * 2 ** max(attempts - 1, 0), timedelta(hours=12))


@dataclass
class PushRun:
    client_id: UUID
    pushed: dict[str, int] = field(default_factory=dict)
    failed: dict[str, int] = field(default_factory=dict)
    suppressed: int = 0
    waiting: dict[str, str] = field(default_factory=dict)  # channel → why it is off


async def _send(setup: ChannelSetup, leads: list[OutboundLead]) -> PushResult:
    assert setup.integration is not None and setup.mapping is not None
    campaign = setup.mapping.external_campaign_id
    if setup.channel == Channel.LINKEDIN:
        sender = factory.linkedin_sender_for(setup.integration)
        return await sender.add_leads(campaign, setup.mapping.linkedin_account_id, leads)
    email_sender = factory.email_sender_for(setup.integration)
    return await email_sender.add_leads(campaign, leads)


async def _claim(
    client_id: UUID,
    setup: ChannelSetup,
    linkedin_ready: bool,
    now: datetime,
    lead_ids: list[UUID] | None,
    run: PushRun,
) -> list[OutboundLead]:
    settings = get_settings()
    channel = setup.channel
    query = (
        select(MessageSet, Lead)
        .join(Lead, Lead.id == MessageSet.lead_id)
        .where(
            *pending(client_id, channel),
            MessageSet.push_attempts < MAX_PUSH_ATTEMPTS,
            or_(MessageSet.next_push_at.is_(None), MessageSet.next_push_at <= now),
            or_(MessageSet.push_claimed_until.is_(None), MessageSet.push_claimed_until < now),
        )
        .order_by(MessageSet.approved_at, MessageSet.id)
        .limit(settings.push_batch_size)
        .with_for_update(of=MessageSet, skip_locked=True)
    )
    if channel == Channel.EMAIL:
        query = query.where(
            email_due(now, timedelta(days=settings.email_stagger_days), linkedin_ready)
        )
    if lead_ids is not None:
        query = query.where(Lead.id.in_(lead_ids))

    ctx = TenantContext.system(client_id)
    batch: list[OutboundLead] = []
    async with client_session(client_id) as db:
        for message_set, lead in (await db.execute(query)).all():
            match = await suppression_for(db, ctx, lead)
            if match is not None:
                await stop_suppressed(db, lead, match, ACTOR)
                run.suppressed += 1
                continue
            message_set.push_claimed_until = now + CLAIM
            batch.append(
                OutboundLead(
                    ref=str(message_set.id),
                    first_name=lead.first_name,
                    last_name=lead.last_name,
                    title=lead.title,
                    company_name=lead.company_name,
                    email=lead.email,
                    linkedin_url=lead.linkedin_url,
                    location=lead.location,
                    variables=channel_variables(message_set.variables, channel),
                )
            )
        await db.commit()
    return batch


async def _sets(db: AsyncSession, client_id: UUID, refs: list[str]) -> list[MessageSet]:
    rows = await db.scalars(
        select(MessageSet)
        .where(MessageSet.client_id == client_id, MessageSet.id.in_([UUID(r) for r in refs]))
        .with_for_update()
    )
    return list(rows)


async def _record_success(
    client_id: UUID, setup: ChannelSetup, refs: list[str], result: PushResult, now: datetime
) -> None:
    via = setup.integration.provider.value if setup.integration else "unknown"
    async with client_session(client_id) as db:
        for message_set in await _sets(db, client_id, refs):
            lead = await db.get(Lead, message_set.lead_id)
            assert lead is not None
            campaign = setup.mapping.external_campaign_id if setup.mapping else None
            await mark_sent(db, message_set, lead, setup.channel, via, now, ACTOR, campaign)
        audit.record(
            db,
            TenantContext.system(client_id),
            "leads.pushed",
            target_type="campaign_mapping",
            target_id=setup.mapping.id if setup.mapping else None,
            details={"channel": setup.channel.value, "leads": len(refs), **result.model_dump()},
        )
        await db.commit()
    if result.failed:
        log.warning(
            "push partly refused client=%s channel=%s failed=%d of %d",
            client_id,
            setup.channel.value,
            result.failed,
            len(refs),
        )


async def _record_failure(
    client_id: UUID, setup: ChannelSetup, refs: list[str], exc: Exception, now: datetime
) -> None:
    auth = isinstance(exc, ProviderAuthError)
    label = PROVIDER_LABEL[CHANNEL_PROVIDER[setup.channel]]
    error = f"{label} rejected the API key" if auth else str(exc)[:500]
    async with client_session(client_id) as db:
        if auth and setup.integration is not None:
            integration = await db.get(Integration, setup.integration.id)
            if integration is not None:
                integration.status = IntegrationStatus.INVALID
        for message_set in await _sets(db, client_id, refs):
            message_set.push_claimed_until = None
            message_set.push_error = error
            if auth:  # the key, not the leads: no attempt counted, waits for a new key
                continue
            message_set.push_attempts += 1
            message_set.next_push_at = now + backoff(message_set.push_attempts)
            if message_set.push_attempts >= MAX_PUSH_ATTEMPTS:
                log.error(
                    "ALERT push gave up client=%s set=%s channel=%s after %d attempts",
                    client_id,
                    message_set.id,
                    setup.channel.value,
                    message_set.push_attempts,
                )
        audit.record(
            db,
            TenantContext.system(client_id),
            "leads.push_failed",
            target_type="campaign_mapping",
            target_id=setup.mapping.id if setup.mapping else None,
            details={"channel": setup.channel.value, "leads": len(refs), "error": error[:200]},
        )
        await db.commit()


async def push_client(
    client_id: UUID, *, now: datetime | None = None, lead_ids: list[UUID] | None = None
) -> PushRun:
    """Push everything due for one client. ``lead_ids`` limits the run to those leads."""
    now = now or datetime.now(UTC)
    run = PushRun(client_id)
    async with client_session(client_id) as db:
        setups = await channel_setups(db, client_id)
    linkedin_ready = setups[Channel.LINKEDIN].ready

    for channel in (Channel.LINKEDIN, Channel.EMAIL):
        setup = setups[channel]
        if not setup.ready:
            run.waiting[channel.value] = setup.problem or "not ready"
            continue
        for _ in range(MAX_BATCHES):
            batch = await _claim(client_id, setup, linkedin_ready, now, lead_ids, run)
            if not batch:
                break
            refs = [lead.ref for lead in batch]
            try:
                result = await _send(setup, batch)
            except (ProviderError, ValueError) as exc:
                log.warning(
                    "push failed client=%s channel=%s leads=%d: %s",
                    client_id,
                    channel.value,
                    len(batch),
                    type(exc).__name__,
                )
                await _record_failure(client_id, setup, refs, exc, now)
                run.failed[channel.value] = run.failed.get(channel.value, 0) + len(batch)
                if isinstance(exc, ProviderAuthError):
                    run.waiting[channel.value] = "API key rejected"
                break  # retried by the next run, after backoff
            await _record_success(client_id, setup, refs, result, now)
            run.pushed[channel.value] = run.pushed.get(channel.value, 0) + len(batch)

    log.info(
        "push done client=%s pushed=%s failed=%s suppressed=%d waiting=%s",
        client_id,
        run.pushed,
        run.failed,
        run.suppressed,
        run.waiting,
    )
    return run
