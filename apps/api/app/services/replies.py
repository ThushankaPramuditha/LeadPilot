"""Reply classification and the replies list (CLS-01–03, §8.5, §10.6).

``classify`` runs in three phases, like research:

1. Read the reply, the lead and what the lead replied to. A reply already classified
   is skipped. With the monthly budget reached, the reply goes to review unclassified.
2. Call the classifier, outside any transaction.
3. Lock the reply and store the result. Below ``CLASSIFIER_REVIEW_THRESHOLD`` the
   label is only a suggestion: the reply goes to review and the lead is not moved,
   except that an unsubscribe is always applied. Otherwise ``reply_routing.route``
   moves the lead; an `interested` lead is then alerted (``services.alerts``).

A reply whose classification failed stays unclassified and in review;
``classify_pending_replies`` tries it again.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.classifier import ReplyClassification, classify_reply
from app.agents.llm import LLMClient, LLMError
from app.config import get_settings
from app.core import audit
from app.core.db import client_session, system_session
from app.core.errors import NotFound
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.enums import IntegrationProvider, LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.reply import Reply
from app.models.webhook_event import WebhookEvent
from app.services import alerts, reply_routing
from app.services.costs import DbCostTracker
from app.services.sourcing import budget_exhausted

log = logging.getLogger(__name__)

ACTOR = "system:classifier"
RETRY_WINDOW = timedelta(days=3)


@dataclass
class ClassifyRun:
    reply_id: UUID
    outcome: str  # routed | review | skipped | failed
    label: str | None = None
    detail: str | None = None


# ---------------------------------------------------------------- what was replied to


def replied_to(event: WebhookEvent | None, message_set: MessageSet | None) -> str | None:
    """The message the lead answered, from the webhook payload or the sent messages."""
    payload: dict[str, Any] = event.payload if event is not None else {}
    variables = message_set.variables if message_set is not None else {}
    if event is not None and event.provider == IntegrationProvider.INSTANTLY:
        step = payload.get("step")
        if isinstance(step, int) and 1 <= step <= 3:
            body = variables.get(f"email_{step}_body")
            if body:
                return body
        return variables.get("email_1_body")
    if event is not None and event.provider == IntegrationProvider.HEYREACH:
        messages = payload.get("recent_messages")
        if isinstance(messages, list):
            sent = [
                m.get("message")
                for m in messages
                if isinstance(m, dict) and m.get("is_reply") is False and m.get("message")
            ]
            if sent:
                return str(sent[-1])
        return variables.get("li_msg_1")
    return None


# ---------------------------------------------------------------- classify


async def _to_review(client_id: UUID, reply_id: UUID) -> None:
    async with client_session(client_id) as db:
        reply = await db.get(Reply, reply_id, with_for_update=True)
        if reply is not None and reply.classification is None:
            reply.needs_review = True
            await db.commit()


async def classify(
    client_id: UUID,
    reply_id: UUID,
    *,
    llm: LLMClient | None = None,
    now: datetime | None = None,
) -> ClassifyRun:
    now = now or datetime.now(UTC)

    # 1. read
    async with client_session(client_id) as db:
        reply = await db.get(Reply, reply_id)
        if reply is None or reply.client_id != client_id:
            return ClassifyRun(reply_id, "skipped", detail="reply not found")
        if reply.classification is not None:
            return ClassifyRun(reply_id, "skipped", detail="already classified")
        lead = await db.get(Lead, reply.lead_id)
        client = await db.get(Client, client_id)
        assert lead is not None and client is not None
        if await budget_exhausted(db, client, now):
            reply.needs_review = True
            reply.summary = "Not classified: monthly budget reached"
            await db.commit()
            return ClassifyRun(reply_id, "review", detail="monthly budget reached")
        event = (
            await db.get(WebhookEvent, reply.webhook_event_id) if reply.webhook_event_id else None
        )
        message_set = await db.scalar(
            select(MessageSet)
            .where(MessageSet.lead_id == lead.id, MessageSet.client_id == client_id)
            .order_by(MessageSet.version.desc())
            .limit(1)
        )
        answered = replied_to(event, message_set)
        text, channel = reply.text, reply.channel.value
        person = (lead.first_name, lead.last_name, lead.title, lead.company_name)
        lead_id = lead.id

    # 2. classify, outside any transaction
    try:
        result = await classify_reply(
            text,
            channel=channel,
            replied_to=answered,
            first_name=person[0],
            last_name=person[1],
            title=person[2],
            company=person[3],
            today=now.date(),
            costs=DbCostTracker(client_id, lead_id),
            client=llm,
        )
    except LLMError as exc:
        log.warning(
            "classify failed client=%s reply=%s: %s", client_id, reply_id, type(exc).__name__
        )
        await _to_review(client_id, reply_id)
        return ClassifyRun(reply_id, "failed", detail=type(exc).__name__)

    # 3. record
    threshold = get_settings().classifier_review_threshold
    confident = result.confidence >= threshold
    async with client_session(client_id) as db:
        reply = await db.get(Reply, reply_id, with_for_update=True)
        if reply is None or reply.classification is not None:
            return ClassifyRun(reply_id, "skipped", detail="classified meanwhile")
        lead = await db.get(Lead, reply.lead_id)
        assert lead is not None
        ctx = TenantContext.system(client_id)
        if confident or result.label == "unsubscribe":
            routed = await reply_routing.route(db, ctx, reply, lead, result, actor=ACTOR, now=now)
            if not confident:
                reply.needs_review = True  # applied, but a person should confirm it
            outcome = "review" if reply.needs_review else "routed"
        else:
            reply_routing.store(reply, result, actor=ACTOR, now=now, needs_review=True)
            routed = reply_routing.Routed(status_changed=False, alert=False)
            outcome = "review"
        await db.commit()

    log.info(
        "reply classified client=%s reply=%s label=%s confidence=%.2f outcome=%s",
        client_id,
        reply_id,
        result.label,
        result.confidence,
        outcome,
    )
    if routed.alert:
        await alerts.alert_interested(client_id, reply_id, now=now)
    return ClassifyRun(reply_id, outcome, result.label)


# ---------------------------------------------------------------- by a person


async def classify_by_hand(
    db: AsyncSession, ctx: TenantContext, reply_id: UUID, result: ReplyClassification
) -> tuple[Reply, bool]:
    """A person sets the label. Returns the reply and whether an alert is due.

    The caller sends the alert after this commits (``tasks.classifier.send_alert``).
    """
    reply = await db.scalar(
        select(Reply)
        .where(Reply.id == reply_id, Reply.client_id == ctx.client_id)
        .with_for_update()
    )
    if reply is None:
        raise NotFound("Reply not found")
    lead = await db.get(Lead, reply.lead_id)
    assert lead is not None
    before = reply.classification
    if not result.summary and reply.classification is not None and reply.summary:
        result = result.model_copy(update={"summary": reply.summary})
    routed = await reply_routing.route(
        db, ctx, reply, lead, result, actor=ctx.actor, now=datetime.now(UTC), reviewed=True
    )
    audit.record(
        db,
        ctx,
        "reply.classified",
        target_type="reply",
        target_id=reply.id,
        details={
            "lead": str(lead.id),
            "from": before,
            "to": result.label,
            "lead_status": lead.status.value,
        },
    )
    await db.commit()
    return reply, routed.alert


# ---------------------------------------------------------------- lists


@dataclass
class ReplyRow:
    reply: Reply
    lead: Lead


async def list_replies(
    db: AsyncSession,
    ctx: TenantContext,
    *,
    needs_review: bool | None = None,
    classification: str | None = None,
    lead_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ReplyRow], int]:
    conditions = [Reply.client_id == ctx.client_id]
    if needs_review is not None:
        conditions.append(Reply.needs_review.is_(needs_review))
    if classification == "unclassified":
        conditions.append(Reply.classification.is_(None))
    elif classification:
        conditions.append(Reply.classification == classification)
    if lead_id is not None:
        conditions.append(Reply.lead_id == lead_id)
    total = await db.scalar(select(func.count()).select_from(Reply).where(*conditions)) or 0
    rows = await db.execute(
        select(Reply, Lead)
        .join(Lead, Lead.id == Reply.lead_id)
        .where(*conditions)
        .order_by(Reply.received_at.desc(), Reply.id)
        .limit(limit)
        .offset(offset)
    )
    return [ReplyRow(r, lead) for r, lead in rows], total


async def replies_for_event(client_id: UUID, event_id: UUID) -> list[UUID]:
    """Unclassified replies stored from one webhook event."""
    async with client_session(client_id) as db:
        rows = await db.scalars(
            select(Reply.id).where(
                Reply.client_id == client_id,
                Reply.webhook_event_id == event_id,
                Reply.classification.is_(None),
            )
        )
        return list(rows)


async def pending_replies(
    now: datetime | None = None, *, older_than: timedelta = timedelta(minutes=2)
) -> tuple[list[tuple[UUID, UUID]], list[tuple[UUID, UUID]]]:
    """(to classify, to alert), across clients (system session).

    To classify: unclassified replies from the last ``RETRY_WINDOW``. To alert:
    `interested` replies without an alert, classified in the last day.
    """
    now = now or datetime.now(UTC)
    async with system_session() as db:
        classify_rows = await db.execute(
            select(Reply.client_id, Reply.id)
            .where(
                Reply.classification.is_(None),
                Reply.created_at < now - older_than,
                Reply.created_at > now - RETRY_WINDOW,
            )
            .order_by(Reply.created_at)
            .limit(200)
        )
        alert_rows = await db.execute(
            select(Reply.client_id, Reply.id)
            .join(Lead, Lead.id == Reply.lead_id)
            .where(
                Reply.classification == "interested",
                Reply.alerted_at.is_(None),
                Reply.classified_at < now - older_than,
                Reply.classified_at > now - timedelta(days=1),
                Lead.status == LeadStatus.INTERESTED,
            )
            .limit(200)
        )
        return [(c, r) for c, r in classify_rows], [(c, r) for c, r in alert_rows]
