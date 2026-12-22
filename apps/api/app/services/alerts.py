"""Interested-reply alerts to the client's admins by email and Slack (CLS-03, §10.6).

Three phases, so no transaction stays open while SMTP or Slack is called:

1. Claim: lock the reply and set ``alerted_at``. A reply that already has it, or is no
   longer `interested`, is skipped, so a lead is alerted at most once per reply.
2. Send: email to every `client_admin` user (when SMTP is configured) and a message to
   the client's Slack webhook (when one is connected).
3. Record: an audit row ``reply.alerted`` with the channels used. If every channel
   failed, ``alerted_at`` is cleared so ``classify_pending_replies`` tries again.

The alert carries the lead's name, the classifier's summary and a link to the lead,
never the reply text itself. Nothing here logs lead details.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.enums import IntegrationProvider, IntegrationStatus, UserRole
from app.models.integration import Integration
from app.models.lead import Lead
from app.models.reply import Reply
from app.models.user import User
from app.providers import factory
from app.providers.factory import Credential
from app.providers.http import ProviderAuthError, ProviderError
from app.providers.notify import SmtpMailer

log = logging.getLogger(__name__)


@dataclass
class AlertRun:
    reply_id: UUID
    outcome: str  # sent | failed | skipped | no_channel
    sent: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AlertContent:
    subject: str
    body: str
    slack: str


def slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def content(lead: Lead, reply: Reply) -> AlertContent:
    name = " ".join(p for p in (lead.first_name, lead.last_name) if p) or "A lead"
    role = " at ".join(p for p in (lead.title, lead.company_name) if p)
    who = f"{name} ({role})" if role else name
    link = f"{get_settings().web_app_url.rstrip('/')}/leads/{lead.id}"
    summary = reply.summary or "(no summary)"
    channel = reply.channel.value
    body = (
        f"{who} replied on {channel} and is interested.\n\n"
        f"Summary: {summary}\n\n"
        f"Open the lead: {link}\n"
    )
    slack = (
        f":tada: *{slack_escape(who)}* replied on {channel} and is interested.\n"
        f">{slack_escape(summary)}\n<{link}|Open the lead>"
    )
    return AlertContent(f"Interested reply: {name}", body, slack)


@dataclass(frozen=True)
class Recipients:
    admins: list[str]
    slack: Integration | None


async def recipients(db: AsyncSession, client_id: UUID) -> Recipients:
    """The client's admins' emails and its active Slack integration."""
    admins = list(
        await db.scalars(
            select(User.email).where(
                User.client_id == client_id, User.role == UserRole.CLIENT_ADMIN
            )
        )
    )
    slack = await db.scalar(
        select(Integration).where(
            Integration.client_id == client_id,
            Integration.provider == IntegrationProvider.SLACK,
            Integration.status == IntegrationStatus.ACTIVE,
        )
    )
    return Recipients(admins, slack)


async def send(
    client_id: UUID, to: Recipients, message: AlertContent, mailer: SmtpMailer
) -> tuple[list[str], list[str]]:
    """Email the admins and post to Slack, outside any transaction: (sent, failed).

    A Slack URL Slack rejects marks the integration ``invalid``.
    """
    sent: list[str] = []
    failed: list[str] = []
    if to.admins and mailer.configured():
        try:
            await mailer.send(to.admins, message.subject, message.body)
            sent.append("email")
        except ProviderError as exc:
            log.warning("alert email failed client=%s: %s", client_id, exc)
            failed.append("email")
    if to.slack is not None:
        try:
            await factory.slack_for(Credential.of_integration(to.slack)).send(message.slack)
            sent.append("slack")
        except ProviderAuthError:
            failed.append("slack")
            async with client_session(client_id) as db:
                row = await db.get(Integration, to.slack.id)
                if row is not None:
                    row.status = IntegrationStatus.INVALID
                    await db.commit()
        except ProviderError as exc:
            log.warning("alert slack failed client=%s: %s", client_id, exc)
            failed.append("slack")
    return sent, failed


async def alert_interested(
    client_id: UUID,
    reply_id: UUID,
    *,
    mailer: SmtpMailer | None = None,
    now: datetime | None = None,
) -> AlertRun:
    now = now or datetime.now(UTC)
    mailer = mailer or SmtpMailer()

    # 1. claim
    async with client_session(client_id) as db:
        reply = await db.scalar(
            select(Reply)
            .where(Reply.id == reply_id, Reply.client_id == client_id)
            .with_for_update(skip_locked=True)
        )
        if reply is None or reply.alerted_at is not None or reply.classification != "interested":
            return AlertRun(reply_id, "skipped")
        lead = await db.get(Lead, reply.lead_id)
        assert lead is not None
        to = await recipients(db, client_id)
        message = content(lead, reply)
        reply.alerted_at = now
        await db.commit()

    # 2. send, outside any transaction
    sent, failed = await send(client_id, to, message, mailer)
    run = AlertRun(reply_id, "sent", sent, failed)
    if not run.sent:
        run.outcome = "failed" if run.failed else "no_channel"
    if run.outcome == "no_channel":
        log.info("no alert channel client=%s reply=%s (set SMTP or Slack)", client_id, reply_id)

    # 3. record
    async with client_session(client_id) as db:
        if run.outcome == "failed":
            claimed = await db.get(Reply, reply_id, with_for_update=True)
            if claimed is not None:
                claimed.alerted_at = None
        audit.record(
            db,
            TenantContext.system(client_id),
            "reply.alerted",
            target_type="lead",
            target_id=lead.id,
            details={"reply": str(reply_id), "sent": run.sent, "failed": run.failed},
        )
        await db.commit()
    return run
