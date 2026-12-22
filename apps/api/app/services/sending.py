"""What is waiting to be sent, per channel (§10.3, ORC-01): shared by the push job
(``orchestrator.push``) and the CSV hand-off (``services.exports``).

A message set is *pending* on a channel when it is approved, the lead is still
`approved` or `in_sequence`, the set holds that channel's variables, the lead has the
channel's identity (LinkedIn URL / deliverable email) and nothing was sent there yet.

A channel is *ready* for automatic pushing when its tool (HeyReach / Instantly) is
connected with a working key and a campaign is mapped. Until then pending leads simply
wait (or are exported to CSV and sent by hand); nothing else in the pipeline needs
the sending tools.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.writing.schemas import CHANNEL_VARIABLES
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.client import Client
from app.models.enums import (
    Channel,
    EmailStatus,
    IntegrationProvider,
    IntegrationStatus,
    LeadStatus,
)
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.providers.factory import Credential
from app.services import credentials, plans
from app.services.lead_status import transition
from app.services.suppression import SuppressionMatch, find_suppression

CHANNEL_PROVIDER: dict[Channel, IntegrationProvider] = {
    Channel.LINKEDIN: IntegrationProvider.HEYREACH,
    Channel.EMAIL: IntegrationProvider.INSTANTLY,
}
PROVIDER_LABEL = {
    IntegrationProvider.HEYREACH: "HeyReach",
    IntegrationProvider.INSTANTLY: "Instantly",
}
SENDABLE = (LeadStatus.APPROVED, LeadStatus.IN_SEQUENCE)
MAX_PUSH_ATTEMPTS = 5  # then the set stops being pushed (ORC-06)


def pushed_column(channel: Channel) -> Any:
    return (
        MessageSet.pushed_linkedin_at if channel == Channel.LINKEDIN else MessageSet.pushed_email_at
    )


def has_identity(channel: Channel) -> ColumnElement[bool]:
    if channel == Channel.LINKEDIN:
        return Lead.linkedin_url.is_not(None)
    return and_(Lead.email.is_not(None), Lead.email_status != EmailStatus.INVALID)


def pending(client_id: Any, channel: Channel) -> list[ColumnElement[bool]]:
    """WHERE clauses for sets waiting on ``channel`` (join MessageSet → Lead)."""
    return [
        MessageSet.client_id == client_id,
        Lead.client_id == client_id,
        MessageSet.approved_at.is_not(None),
        Lead.status.in_(SENDABLE),
        pushed_column(channel).is_(None),
        MessageSet.variables.has_key(CHANNEL_VARIABLES[channel][0]),
        has_identity(channel),
    ]


def channel_variables(variables: dict[str, str], channel: Channel) -> dict[str, str]:
    return {k: variables[k] for k in CHANNEL_VARIABLES[channel] if k in variables}


@dataclass(frozen=True)
class ChannelSetup:
    channel: Channel
    integration: Credential | None  # the client's own key or the platform's
    mapping: CampaignMapping | None
    problem: str | None  # why automatic pushing is off; None = ready

    @property
    def ready(self) -> bool:
        return self.problem is None


async def channel_setups(db: AsyncSession, client_id: Any) -> dict[Channel, ChannelSetup]:
    integrations = await credentials.resolve_all(db, client_id, CHANNEL_PROVIDER.values())
    client = await db.get(Client, client_id)
    allowed = await plans.allowed_channels(db, client) if client else None
    mappings = {
        m.channel: m
        for m in await db.scalars(
            select(CampaignMapping).where(CampaignMapping.client_id == client_id)
        )
    }
    setups = {}
    for channel, provider in CHANNEL_PROVIDER.items():
        integration, mapping = integrations.get(provider), mappings.get(channel)
        # Clients read these: no provider names, and what is left is LeadPilot's to fix.
        name = "LinkedIn" if channel == Channel.LINKEDIN else "Email"
        problem: str | None = None
        if allowed is not None and channel not in allowed:
            problem = f"{name} is not part of your plan"
        elif integration is None:
            problem = f"{name} sending is not set up yet"
        elif integration.status == IntegrationStatus.INVALID:
            problem = f"{name} sending needs attention from LeadPilot"
        elif integration.status != IntegrationStatus.ACTIVE:
            problem = f"{name} sending is being checked"
        elif mapping is None:
            problem = f"{name} sending is being set up for your company"
        elif channel == Channel.LINKEDIN and not mapping.linkedin_account_id:
            problem = "LinkedIn sending is being set up for your company"
        setups[channel] = ChannelSetup(channel, integration, mapping, problem)
    return setups


async def suppression_for(
    db: AsyncSession, ctx: TenantContext, lead: Lead
) -> SuppressionMatch | None:
    """Re-checked immediately before every send (CMP-04)."""
    return await find_suppression(
        db,
        ctx,
        email=lead.email,
        company_domain=lead.company_domain,
        linkedin_url=lead.linkedin_url,
    )


async def stop_suppressed(
    db: AsyncSession, lead: Lead, match: SuppressionMatch, actor: str
) -> None:
    reason = f"suppressed before sending: {match.reason.value} ({match.matched_on})"
    to = LeadStatus.REJECTED if lead.status == LeadStatus.APPROVED else LeadStatus.CLOSED
    await transition(db, lead, to, reason, actor)


async def mark_sent(
    db: AsyncSession,
    message_set: MessageSet,
    lead: Lead,
    channel: Channel,
    via: str,
    now: datetime,
    actor: str,
    campaign_id: str | None = None,
) -> None:
    """Record a send on one channel and move the lead into `in_sequence` (first send).
    ``campaign_id`` is the provider campaign (None for a CSV hand-off)."""
    if channel == Channel.LINKEDIN:
        message_set.pushed_linkedin_at, message_set.pushed_linkedin_via = now, via
        message_set.pushed_linkedin_campaign_id = campaign_id
    else:
        message_set.pushed_email_at, message_set.pushed_email_via = now, via
        message_set.pushed_email_campaign_id = campaign_id
    message_set.push_claimed_until = None
    message_set.push_error = None
    message_set.next_push_at = None
    message_set.push_attempts = 0
    lead.last_contacted_at = now
    if lead.status == LeadStatus.APPROVED:
        await transition(
            db,
            lead,
            LeadStatus.IN_SEQUENCE,
            f"sent on {channel.value}" + (" (exported as CSV)" if via == "csv" else ""),
            actor,
        )


@dataclass(frozen=True)
class ChannelStatus:
    channel: Channel
    provider: IntegrationProvider
    ready: bool
    problem: str | None
    waiting: int  # approved leads not yet sent on this channel


async def sending_status(db: AsyncSession, ctx: TenantContext) -> Sequence[ChannelStatus]:
    setups = await channel_setups(db, ctx.client_id)
    out = []
    for channel, setup in setups.items():
        waiting = await db.scalar(
            select(func.count())
            .select_from(MessageSet)
            .join(Lead, Lead.id == MessageSet.lead_id)
            .where(*pending(ctx.client_id, channel))
        )
        out.append(
            ChannelStatus(
                channel, CHANNEL_PROVIDER[channel], setup.ready, setup.problem, waiting or 0
            )
        )
    return out
