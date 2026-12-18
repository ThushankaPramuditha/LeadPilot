"""A client's LinkedIn accounts and inboxes, connected from onboarding (phase 3).

The client signs in here; the login goes straight to the sending tool LeadPilot runs
for it (HeyReach for LinkedIn, Instantly for email) and is never stored or logged by
LeadPilot. A ``SenderAccount`` row only records which account it is and its state.

- LinkedIn: HeyReach starts the login and answers at once; the page polls
  (``refresh``) until it is connected, or asks for the code LinkedIn sent
  (``submit_pin``). A connected account is added to the client's LinkedIn campaign.
- Email: Instantly checks the IMAP/SMTP login when the inbox is added, so it is
  connected (or refused) at once; it is added to the client's email campaign.
- The plan sets how many of each a client may have, and which channels.
- Campaigns: if the client's campaign for the channel is not chosen yet, accounts
  are added to it when it is (``attach_pending``, called after mapping).
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.errors import NotFound, Unprocessable, UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.client import Client
from app.models.enums import Channel, IntegrationProvider, SenderStatus
from app.models.sender_account import SenderAccount
from app.providers.base import InboxSetup
from app.providers.factory import Credential, inbox_accounts_for, linkedin_accounts_for
from app.providers.http import ProviderAuthError, ProviderError
from app.services import credentials, plans

log = logging.getLogger(__name__)

# A login just started can read as not connected yet; give it this long before a
# status without a reason counts as failed.
LOGIN_GRACE = timedelta(minutes=3)

InboxKind = Literal["gmail", "outlook", "other"]
# Instantly provider codes and the IMAP/SMTP servers of the common providers.
INBOX_PRESETS: dict[str, tuple[int, str, int, str, int]] = {
    "gmail": (2, "imap.gmail.com", 993, "smtp.gmail.com", 587),
    "outlook": (3, "outlook.office365.com", 993, "smtp.office365.com", 587),
}


async def list_senders(db: AsyncSession, ctx: TenantContext) -> Sequence[SenderAccount]:
    rows = await db.scalars(
        select(SenderAccount)
        .where(SenderAccount.client_id == ctx.client_id)
        .order_by(SenderAccount.channel, SenderAccount.created_at)
    )
    return rows.all()


async def _get(db: AsyncSession, ctx: TenantContext, sender_id: UUID) -> SenderAccount:
    row = await db.get(SenderAccount, sender_id)
    if row is None or row.client_id != ctx.client_id:
        raise NotFound("Account not found")
    return row


async def _check_plan(db: AsyncSession, ctx: TenantContext, channel: Channel) -> None:
    client = await db.get(Client, ctx.client_id)
    plan = await plans.plan_of(db, client) if client else None
    if plan is None:
        raise Unprocessable("Choose a plan first")
    if channel.value not in plan.channels:
        raise Unprocessable(f"{channel.value.capitalize()} is not part of your plan")
    allowed = plan.linkedin_accounts if channel == Channel.LINKEDIN else plan.inboxes
    used = await db.scalar(
        select(func.count())
        .select_from(SenderAccount)
        .where(
            SenderAccount.client_id == ctx.client_id,
            SenderAccount.channel == channel,
            SenderAccount.status != SenderStatus.FAILED,
        )
    )
    if (used or 0) >= allowed:
        what = "LinkedIn accounts" if channel == Channel.LINKEDIN else "inboxes"
        raise Unprocessable(f"Your plan includes {allowed} {what}; remove one or upgrade")


async def _tool(db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider) -> Credential:
    credential = await credentials.resolve_active(db, ctx.client_id, provider)
    if credential is None:
        tool = "LinkedIn sending" if provider == IntegrationProvider.HEYREACH else "Email sending"
        raise Unprocessable(f"{tool} is not ready yet; LeadPilot is setting it up")
    return credential


def _refused(exc: ProviderError, what: str) -> Exception:
    """A provider error as a message for the client (without the provider's internals)."""
    if isinstance(exc, ProviderAuthError):
        # Not the key being wrong (it was checked): the tool refused this feature.
        log.warning("%s refused %s: %s", exc.provider, what, exc)
        return Unprocessable(f"Could not {what}: the sending tool refused. LeadPilot is notified.")
    if exc.status_code and 400 <= exc.status_code < 500:
        return Unprocessable(f"Could not {what}: {str(exc).split(': ', 1)[-1]}")
    return UpstreamUnavailable(f"Could not {what} right now; try again in a minute")


async def _campaign_for(db: AsyncSession, ctx: TenantContext, channel: Channel) -> str | None:
    return await db.scalar(
        select(CampaignMapping.external_campaign_id).where(
            CampaignMapping.client_id == ctx.client_id, CampaignMapping.channel == channel
        )
    )


async def _attach(db: AsyncSession, ctx: TenantContext, row: SenderAccount) -> None:
    """Add a connected account to the client's campaign for its channel, if chosen."""
    if row.status != SenderStatus.CONNECTED or row.in_campaign or not row.external_id:
        return
    campaign_id = await _campaign_for(db, ctx, row.channel)
    if campaign_id is None:
        return  # added when the campaign is chosen (attach_pending)
    try:
        if row.channel == Channel.LINKEDIN:
            tool = linkedin_accounts_for(await _tool(db, ctx, IntegrationProvider.HEYREACH))
            await tool.add_accounts_to_campaign(campaign_id, [row.external_id])
        else:
            inbox = inbox_accounts_for(await _tool(db, ctx, IntegrationProvider.INSTANTLY))
            await inbox.add_account_to_campaign(campaign_id, row.external_id)
    except (ProviderError, Unprocessable) as exc:
        log.warning("could not add sender %s to campaign: %s", row.id, exc)
        return  # tried again on the next refresh or mapping
    row.in_campaign = True


async def attach_pending(db: AsyncSession, ctx: TenantContext) -> None:
    """Add every connected account not yet in its campaign (after a campaign is chosen)."""
    for row in await list_senders(db, ctx):
        await _attach(db, ctx, row)
    await db.commit()


# ---------------------------------------------------------------- LinkedIn


async def connect_linkedin(
    db: AsyncSession, ctx: TenantContext, email: str, password: str, country: str
) -> SenderAccount:
    """Start connecting a LinkedIn account. ``password`` goes to HeyReach only."""
    address = email.strip().lower()
    await _check_plan(db, ctx, Channel.LINKEDIN)
    existing = await db.scalar(
        select(SenderAccount).where(
            SenderAccount.client_id == ctx.client_id,
            SenderAccount.channel == Channel.LINKEDIN,
            SenderAccount.address == address,
        )
    )
    if existing is not None and existing.status != SenderStatus.FAILED:
        raise Unprocessable("This LinkedIn account is already connected or connecting")
    tool = linkedin_accounts_for(await _tool(db, ctx, IntegrationProvider.HEYREACH))
    try:
        account_id = await tool.connect_account(address, password, country)
    except ProviderError as exc:
        raise _refused(exc, "start the LinkedIn sign-in") from None
    row = existing or SenderAccount(client_id=ctx.client_id, channel=Channel.LINKEDIN)
    row.address = address
    row.external_id = account_id
    row.status = SenderStatus.CONNECTING
    row.failure_reason = None
    row.in_campaign = False
    db.add(row)
    audit.record(
        db, ctx, "sender.connect_started", target_type="sender", details={"channel": "linkedin"}
    )
    await db.commit()
    await db.refresh(row)
    return row


async def refresh(db: AsyncSession, ctx: TenantContext, sender_id: UUID) -> SenderAccount:
    """Ask HeyReach how a LinkedIn sign-in is going (the page polls this)."""
    row = await _get(db, ctx, sender_id)
    if row.channel != Channel.LINKEDIN or not row.external_id:
        return row
    if row.status in (SenderStatus.CONNECTING, SenderStatus.NEEDS_PIN):
        tool = linkedin_accounts_for(await _tool(db, ctx, IntegrationProvider.HEYREACH))
        try:
            login = await tool.account_status(row.external_id)
        except ProviderError as exc:
            log.warning("status of sender %s: %s", row.id, exc)
            return row
        young = datetime.now(UTC) - row.updated_at < LOGIN_GRACE
        if login.state == "failed" and not login.reason and young:
            pass  # just started: not connected yet is not a failure
        else:
            row.status = SenderStatus(login.state)
            row.failure_reason = login.reason if login.state == "failed" else None
        row.display_name = login.name or row.display_name
        row.profile_url = login.profile_url or row.profile_url
    await _attach(db, ctx, row)
    await db.commit()
    await db.refresh(row)
    return row


async def submit_pin(
    db: AsyncSession, ctx: TenantContext, sender_id: UUID, pin: str
) -> SenderAccount:
    row = await _get(db, ctx, sender_id)
    if row.channel != Channel.LINKEDIN or not row.external_id:
        raise Unprocessable("Only a LinkedIn sign-in takes a code")
    tool = linkedin_accounts_for(await _tool(db, ctx, IntegrationProvider.HEYREACH))
    try:
        await tool.submit_pin(row.external_id, pin.strip())
    except ProviderError as exc:
        if exc.status_code == 409:
            raise Unprocessable("LinkedIn is not waiting for a code for this account") from None
        raise _refused(exc, "send the code") from None
    row.status = SenderStatus.CONNECTING
    await db.commit()
    await db.refresh(row)
    return row


# ---------------------------------------------------------------- email


async def connect_inbox(
    db: AsyncSession,
    ctx: TenantContext,
    *,
    email: str,
    first_name: str,
    last_name: str,
    kind: InboxKind,
    password: str,
    imap_host: str | None = None,
    imap_port: int | None = None,
    smtp_host: str | None = None,
    smtp_port: int | None = None,
) -> SenderAccount:
    """Add an inbox to Instantly (it checks the login). ``password`` goes there only."""
    address = email.strip().lower()
    await _check_plan(db, ctx, Channel.EMAIL)
    existing = await db.scalar(
        select(SenderAccount).where(
            SenderAccount.client_id == ctx.client_id,
            SenderAccount.channel == Channel.EMAIL,
            SenderAccount.address == address,
        )
    )
    if existing is not None and existing.status != SenderStatus.FAILED:
        raise Unprocessable("This inbox is already connected")
    if kind in INBOX_PRESETS:
        code, imap_host, imap_port, smtp_host, smtp_port = INBOX_PRESETS[kind]
    else:
        if not (imap_host and imap_port and smtp_host and smtp_port):
            raise Unprocessable("Enter the IMAP and SMTP servers and ports of your inbox")
        code = 1
    setup = InboxSetup(
        email=address,
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        provider_code=code,
        password=password,
        imap_host=imap_host,
        imap_port=imap_port,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
    )
    tool = inbox_accounts_for(await _tool(db, ctx, IntegrationProvider.INSTANTLY))
    try:
        await tool.create_account(setup)
    except ProviderError as exc:
        raise _refused(exc, "connect this inbox") from None
    row = existing or SenderAccount(client_id=ctx.client_id, channel=Channel.EMAIL)
    row.address = address
    row.external_id = address
    row.status = SenderStatus.CONNECTED
    row.failure_reason = None
    row.display_name = f"{setup.first_name} {setup.last_name}".strip() or None
    row.in_campaign = False
    db.add(row)
    await db.flush()
    await _attach(db, ctx, row)
    audit.record(db, ctx, "sender.connected", target_type="sender", details={"channel": "email"})
    await db.commit()
    await db.refresh(row)
    return row


# ---------------------------------------------------------------- removing


async def remove(db: AsyncSession, ctx: TenantContext, sender_id: UUID) -> None:
    """Disconnect an account from the sending tool and forget it."""
    row = await _get(db, ctx, sender_id)
    if row.external_id:
        try:
            if row.channel == Channel.LINKEDIN:
                tool = linkedin_accounts_for(await _tool(db, ctx, IntegrationProvider.HEYREACH))
                await tool.remove_account(row.external_id)
            else:
                inbox = inbox_accounts_for(await _tool(db, ctx, IntegrationProvider.INSTANTLY))
                await inbox.delete_account(row.external_id)
        except ProviderError as exc:
            if exc.status_code != 404:  # already gone there is fine
                raise _refused(exc, "disconnect this account") from None
    audit.record(
        db,
        ctx,
        "sender.removed",
        target_type="sender",
        target_id=row.id,
        details={"channel": row.channel.value},
    )
    await db.delete(row)
    await db.commit()
