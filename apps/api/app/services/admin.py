"""Platform-admin views across clients: health and costs (ADM-01–03, monitoring).

Cross-tenant by design, so these use ``system_session()`` and are reached only through
routes that require the `platform_admin` role. Every query groups by ``client_id``;
nothing here returns lead names, message text or replies.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from app.core.db import system_session
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import LeadStatus
from app.models.integration import Integration
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.plan import Plan
from app.models.platform_credential import PlatformCredential
from app.models.reply import Reply
from app.models.webhook_event import WebhookEvent
from app.services.costs import _month_start
from app.services.sending import MAX_PUSH_ATTEMPTS

RECENT = timedelta(days=30)


@dataclass
class ClientHealth:
    id: UUID
    name: str
    mode: str
    created_at: datetime
    budget: Decimal | None
    plan: str | None = None  # the plan's name; None: no plan
    plan_id: UUID | None = None
    spend_month: Decimal = Decimal(0)
    leads: dict[str, int] = field(default_factory=dict)  # per status
    integrations: dict[str, str] = field(default_factory=dict)  # provider -> status
    pushes_given_up: int = 0  # approved sets past the attempt limit, not sent
    pushes_retrying: int = 0
    webhook_events_failed: int = 0  # closed with an error, last 30 days
    webhook_events_pending: int = 0
    last_webhook_at: datetime | None = None
    replies_to_review: int = 0
    replies_unclassified: int = 0

    @property
    def problems(self) -> list[str]:
        out = []
        if any(s == "invalid" for s in self.integrations.values()):
            bad = sorted(p for p, s in self.integrations.items() if s == "invalid")
            out.append(f"key rejected: {', '.join(bad)}")
        if self.pushes_given_up:
            out.append(f"{self.pushes_given_up} push(es) gave up")
        if self.webhook_events_failed:
            out.append(f"{self.webhook_events_failed} webhook event(s) failed")
        if self.budget is not None and self.spend_month >= self.budget:
            out.append("monthly budget reached")
        return out


def _by_client(rows: Any) -> dict[UUID, Any]:
    return {client_id: value for client_id, value in rows}


async def client_health(now: datetime | None = None) -> list[ClientHealth]:
    now = now or datetime.now(UTC)
    async with system_session() as db:
        clients = (await db.scalars(select(Client).order_by(Client.name))).all()
        out = {
            c.id: ClientHealth(c.id, c.name, c.mode.value, c.created_at, c.monthly_budget_usd)
            for c in clients
        }

        plan_names = dict((await db.execute(select(Plan.id, Plan.name))).all())
        for c in clients:
            out[c.id].plan = plan_names.get(c.plan_id) if c.plan_id else None
            out[c.id].plan_id = c.plan_id

        def get(client_id: UUID) -> ClientHealth | None:
            return out.get(client_id)

        spend = await db.execute(
            select(CostRecord.client_id, func.sum(CostRecord.cost_usd))
            .where(CostRecord.created_at >= _month_start(now))
            .group_by(CostRecord.client_id)
        )
        for client_id, total in spend:
            if (h := get(client_id)) is not None:
                h.spend_month = total or Decimal(0)

        for client_id, status, n in await db.execute(
            select(Lead.client_id, Lead.status, func.count()).group_by(Lead.client_id, Lead.status)
        ):
            if (h := get(client_id)) is not None:
                h.leads[status.value] = n

        for client_id, provider, key_status in await db.execute(
            select(Integration.client_id, Integration.provider, Integration.status)
        ):
            if (h := get(client_id)) is not None:
                h.integrations[provider.value] = key_status.value
        # Providers a client has no own key for run on the platform's key.
        platform = await db.execute(select(PlatformCredential.provider, PlatformCredential.status))
        for provider, key_status in platform:
            for h in out.values():
                h.integrations.setdefault(provider.value, key_status.value)

        unsent = (MessageSet.pushed_linkedin_at.is_(None)) | (MessageSet.pushed_email_at.is_(None))
        push_rows = await db.execute(
            select(
                MessageSet.client_id,
                func.count().filter(MessageSet.push_attempts >= MAX_PUSH_ATTEMPTS),
                func.count().filter(
                    MessageSet.push_attempts > 0, MessageSet.push_attempts < MAX_PUSH_ATTEMPTS
                ),
            )
            .join(Lead, Lead.id == MessageSet.lead_id)
            .where(
                MessageSet.approved_at.is_not(None),
                MessageSet.push_error.is_not(None),
                unsent,
                Lead.status.in_((LeadStatus.APPROVED, LeadStatus.IN_SEQUENCE)),
            )
            .group_by(MessageSet.client_id)
        )
        for client_id, gave_up, retrying in push_rows:
            if (h := get(client_id)) is not None:
                h.pushes_given_up, h.pushes_retrying = gave_up, retrying

        event_rows = await db.execute(
            select(
                WebhookEvent.client_id,
                func.count().filter(
                    WebhookEvent.processed_at.is_not(None),
                    WebhookEvent.error.is_not(None),
                    WebhookEvent.error != "no matching lead",
                    WebhookEvent.created_at >= now - RECENT,
                ),
                func.count().filter(WebhookEvent.processed_at.is_(None)),
                func.max(WebhookEvent.created_at),
            ).group_by(WebhookEvent.client_id)
        )
        for client_id, failed, pending, last in event_rows:
            if (h := get(client_id)) is not None:
                h.webhook_events_failed, h.webhook_events_pending = failed, pending
                h.last_webhook_at = last

        reply_rows = await db.execute(
            select(
                Reply.client_id,
                func.count().filter(Reply.needs_review.is_(True)),
                func.count().filter(Reply.classification.is_(None)),
            ).group_by(Reply.client_id)
        )
        for client_id, review, unclassified in reply_rows:
            if (h := get(client_id)) is not None:
                h.replies_to_review, h.replies_unclassified = review, unclassified

    return list(out.values())


@dataclass
class ClientCosts:
    client_id: UUID
    name: str
    by_kind: dict[str, Decimal]
    total: Decimal


def month_bounds(month: str | None, now: datetime | None = None) -> tuple[datetime, datetime]:
    """``YYYY-MM`` (default: this month, UTC) → [start, end)."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC) if month else _month_start(now)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


async def costs(month: str | None = None) -> tuple[str, list[ClientCosts], Decimal]:
    start, end = month_bounds(month)
    async with system_session() as db:
        names = _by_client(await db.execute(select(Client.id, Client.name)))
        rows = await db.execute(
            select(CostRecord.client_id, CostRecord.kind, func.sum(CostRecord.cost_usd))
            .where(CostRecord.created_at >= start, CostRecord.created_at < end)
            .group_by(CostRecord.client_id, CostRecord.kind)
        )
    per: dict[UUID, dict[str, Decimal]] = {}
    for client_id, kind, total in rows:
        per.setdefault(client_id, {})[kind.value] = total or Decimal(0)
    items = [
        ClientCosts(cid, names.get(cid, "?"), kinds, sum(kinds.values(), Decimal(0)))
        for cid, kinds in per.items()
    ]
    items.sort(key=lambda c: c.total, reverse=True)
    return start.strftime("%Y-%m"), items, sum((c.total for c in items), Decimal(0))
