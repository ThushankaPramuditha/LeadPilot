"""What a stored webhook event means for the lead (WHK-04–06, §10.5).

``apply_event`` makes the database changes inside the caller's transaction and
returns the cross-channel stops still to be made with the providers
(``orchestrator.stop`` makes them, outside any transaction). Every change is
idempotent, so an event can be applied again after a failed stop.

| Event | Effect |
| --- | --- |
| reply | store the reply (once per event); `in_sequence` → `replied`; stop the other channel |
| auto_reply, connection_accepted, campaign_completed, other | stored only |
| bounce (email, hard) | email `invalid`; close the lead if LinkedIn was never sent |
| unsubscribe | client suppression; close (or reject) the lead; stop the other channel |

Leads are matched by normalised email (Instantly) or LinkedIn URL (HeyReach; then the
HeyReach member id, then email). An event with no matching lead is kept but has no
effect.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.tenancy import TenantContext
from app.models.enums import (
    Channel,
    EmailStatus,
    IntegrationProvider,
    LeadStatus,
    SuppressionReason,
)
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.reply import Reply
from app.models.webhook_event import WebhookEvent
from app.providers.base import InboundEvent
from app.providers.email import instantly
from app.providers.linkedin import heyreach
from app.services.lead_status import transition
from app.services.sending import CHANNEL_PROVIDER, PROVIDER_LABEL
from app.services.suppression import SuppressionTarget, add_suppressions
from app.services.urls import normalize_email, normalize_linkedin_url

CHANNEL_OF = {
    IntegrationProvider.HEYREACH: Channel.LINKEDIN,
    IntegrationProvider.INSTANTLY: Channel.EMAIL,
}
OTHER = {Channel.LINKEDIN: Channel.EMAIL, Channel.EMAIL: Channel.LINKEDIN}


def parse(provider: IntegrationProvider, payload: dict[str, Any]) -> InboundEvent:
    if provider == IntegrationProvider.HEYREACH:
        return heyreach.parse_webhook(payload)
    if provider == IntegrationProvider.INSTANTLY:
        return instantly.parse_webhook(payload)
    raise ValueError(f"{provider.value} sends no webhooks")


@dataclass(frozen=True)
class StopRequest:
    channel: Channel
    provider: IntegrationProvider
    campaign_id: str | None  # None: pushed before campaign ids were stored; use the mapping
    email: str | None
    linkedin_url: str | None
    member_id: str | None


@dataclass
class Applied:
    lead: Lead | None
    stops: list[StopRequest] = field(default_factory=list)


async def _find_lead(db: AsyncSession, event: WebhookEvent, parsed: InboundEvent) -> Lead | None:
    client = Lead.client_id == event.client_id
    email = normalize_email(parsed.email)
    lookups = []
    if event.provider == IntegrationProvider.HEYREACH:
        url = normalize_linkedin_url(parsed.linkedin_url)
        if url:
            lookups.append(Lead.linkedin_url == url)
        if parsed.member_id:
            lookups.append(Lead.heyreach_member_id == parsed.member_id)
    if email:
        lookups.append(Lead.email == email)
    for condition in lookups:
        lead = await db.scalar(select(Lead).where(client, condition).limit(1))
        if lead is not None:
            return lead
    return None


async def _latest_set(db: AsyncSession, lead: Lead) -> MessageSet | None:
    return await db.scalar(
        select(MessageSet)
        .where(MessageSet.lead_id == lead.id, MessageSet.client_id == lead.client_id)
        .order_by(MessageSet.version.desc())
        .limit(1)
    )


async def _stop_other(
    db: AsyncSession, ctx: TenantContext, lead: Lead, channel: Channel, event: WebhookEvent
) -> list[StopRequest]:
    """The stop for the other channel, if the lead was sent there by a tool."""
    other = OTHER[channel]
    message_set = await _latest_set(db, lead)
    if message_set is None:
        return []
    linkedin = other == Channel.LINKEDIN
    sent_at = message_set.pushed_linkedin_at if linkedin else message_set.pushed_email_at
    via = message_set.pushed_linkedin_via if linkedin else message_set.pushed_email_via
    if sent_at is None:
        return []
    provider = CHANNEL_PROVIDER[other]
    if via != provider.value:  # handed off by CSV: we cannot stop it
        audit.record(
            db,
            ctx,
            "lead.stop_by_hand",
            target_type="lead",
            target_id=lead.id,
            details={
                "channel": other.value,
                "tool": PROVIDER_LABEL[provider],
                "event": str(event.id),
            },
        )
        return []
    campaign = (
        message_set.pushed_linkedin_campaign_id
        if linkedin
        else message_set.pushed_email_campaign_id
    )
    return [
        StopRequest(
            channel=other,
            provider=provider,
            campaign_id=campaign,
            email=lead.email,
            linkedin_url=lead.linkedin_url,
            member_id=lead.heyreach_member_id,
        )
    ]


async def apply_event(db: AsyncSession, event: WebhookEvent, now: datetime) -> Applied:
    parsed = parse(event.provider, event.payload)
    lead = await _find_lead(db, event, parsed)
    if lead is None:
        return Applied(None)
    event.lead_id = lead.id
    if event.provider == IntegrationProvider.HEYREACH and parsed.member_id:
        lead.heyreach_member_id = parsed.member_id

    ctx = TenantContext.system(event.client_id)
    actor = f"webhook:{event.provider.value}"
    channel = CHANNEL_OF[event.provider]
    applied = Applied(lead)

    if parsed.kind == "reply":
        exists = await db.scalar(select(Reply.id).where(Reply.webhook_event_id == event.id))
        if exists is None:
            db.add(
                Reply(
                    client_id=event.client_id,
                    lead_id=lead.id,
                    webhook_event_id=event.id,
                    channel=channel,
                    text=parsed.text or "",
                    subject=parsed.subject[:500] if parsed.subject else None,
                    received_at=parsed.occurred_at or now,
                )
            )
        if lead.status == LeadStatus.IN_SEQUENCE:
            await transition(db, lead, LeadStatus.REPLIED, f"replied on {channel.value}", actor)
        applied.stops = await _stop_other(db, ctx, lead, channel, event)

    elif parsed.kind == "bounce" and channel == Channel.EMAIL and parsed.hard_bounce:
        lead.email_status = EmailStatus.INVALID
        message_set = await _latest_set(db, lead)
        linkedin_sent = message_set is not None and message_set.pushed_linkedin_at is not None
        if not linkedin_sent and lead.status == LeadStatus.IN_SEQUENCE:
            await transition(db, lead, LeadStatus.CLOSED, "email bounced, no LinkedIn", actor)

    elif parsed.kind == "unsubscribe":
        target = (
            SuppressionTarget(email=lead.email)
            if channel == Channel.EMAIL and lead.email
            else SuppressionTarget(linkedin_url=lead.linkedin_url)
        )
        await add_suppressions(db, ctx, [target], SuppressionReason.UNSUBSCRIBED)
        reason = f"unsubscribed on {channel.value}"
        if lead.status == LeadStatus.APPROVED:
            await transition(db, lead, LeadStatus.REJECTED, reason, actor)
        elif lead.status in (LeadStatus.IN_SEQUENCE, LeadStatus.REPLIED):
            await transition(db, lead, LeadStatus.CLOSED, reason, actor)
        applied.stops = await _stop_other(db, ctx, lead, channel, event)

    return applied
