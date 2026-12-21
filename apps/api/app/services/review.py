"""Review queue (QA-01–04, §8.4, §13): approve, reject, edit + re-run QA.

The queue holds `researched` leads: copilot leads, and autopilot leads whose messages
failed QA twice. Actions apply to the lead's latest message-set version only. A human
may approve a version that failed QA (they have read it); edits always create a new
version, so an approved version is never changed.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm import LLMClient, LLMError
from app.core import audit
from app.core.errors import Conflict, NotFound, Unprocessable, UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.enums import LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.services.costs import DbCostTracker
from app.services.lead_status import transition
from app.services.messages import check, load_context, next_version

MAX_TEXT = 5000


@dataclass(frozen=True)
class QueueItem:
    message_set: MessageSet
    lead: Lead


async def list_queue(
    db: AsyncSession, ctx: TenantContext, *, limit: int, offset: int
) -> tuple[list[QueueItem], int]:
    latest = (
        select(MessageSet.lead_id, func.max(MessageSet.version).label("version"))
        .where(MessageSet.client_id == ctx.client_id)
        .group_by(MessageSet.lead_id)
        .subquery()
    )
    base = (
        select(MessageSet, Lead)
        .join(
            latest,
            (latest.c.lead_id == MessageSet.lead_id) & (latest.c.version == MessageSet.version),
        )
        .join(Lead, Lead.id == MessageSet.lead_id)
        .where(
            MessageSet.client_id == ctx.client_id,
            Lead.client_id == ctx.client_id,
            Lead.status == LeadStatus.RESEARCHED,
        )
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await db.execute(
        base.order_by(MessageSet.qa_passed, Lead.updated_at, Lead.id).limit(limit).offset(offset)
    )
    return [QueueItem(m, lead) for m, lead in rows], total


async def list_sent(
    db: AsyncSession, ctx: TenantContext, *, limit: int, offset: int
) -> tuple[list[QueueItem], int]:
    """Message sets sent on at least one channel, newest first."""
    sent_at = func.greatest(MessageSet.pushed_linkedin_at, MessageSet.pushed_email_at)
    base = (
        select(MessageSet, Lead)
        .join(Lead, Lead.id == MessageSet.lead_id)
        .where(
            MessageSet.client_id == ctx.client_id,
            Lead.client_id == ctx.client_id,
            (MessageSet.pushed_linkedin_at.is_not(None))
            | (MessageSet.pushed_email_at.is_not(None)),
        )
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await db.execute(
        base.order_by(sent_at.desc(), MessageSet.id).limit(limit).offset(offset)
    )
    return [QueueItem(m, lead) for m, lead in rows], total


async def messages_for_lead(
    db: AsyncSession, ctx: TenantContext, lead_id: UUID
) -> Sequence[MessageSet]:
    rows = await db.scalars(
        select(MessageSet)
        .where(MessageSet.lead_id == lead_id, MessageSet.client_id == ctx.client_id)
        .order_by(MessageSet.version.desc())
    )
    return rows.all()


async def _reviewable(
    db: AsyncSession, ctx: TenantContext, set_id: UUID, *, lock: bool = False
) -> tuple[MessageSet, Lead]:
    message_set = await db.scalar(
        select(MessageSet).where(MessageSet.id == set_id, MessageSet.client_id == ctx.client_id)
    )
    if message_set is None:
        raise NotFound("Message set not found")
    lead = await db.get(Lead, message_set.lead_id, with_for_update=lock)
    if lead is None or lead.client_id != ctx.client_id:
        raise NotFound("Message set not found")
    if lead.status != LeadStatus.RESEARCHED:
        raise Conflict(f"This lead is {lead.status.value}, not waiting for review")
    if message_set.version != await next_version(db, ctx.client_id, lead.id) - 1:
        raise Conflict("A newer version of these messages exists; reload")
    return message_set, lead


async def approve(db: AsyncSession, ctx: TenantContext, set_id: UUID) -> MessageSet:
    message_set, lead = await _reviewable(db, ctx, set_id, lock=True)
    message_set.approved_by = ctx.actor
    message_set.approved_at = datetime.now(UTC)
    note = "approved by reviewer" + ("" if message_set.qa_passed else " (QA had issues)")
    await transition(db, lead, LeadStatus.APPROVED, note, ctx.actor)
    audit.record(
        db,
        ctx,
        "message_set.approved",
        target_type="message_set",
        target_id=message_set.id,
        details={
            "lead_id": str(lead.id),
            "version": message_set.version,
            "qa_passed": message_set.qa_passed,
        },
    )
    await db.commit()
    return message_set


async def reject(db: AsyncSession, ctx: TenantContext, set_id: UUID, reason: str) -> Lead:
    message_set, lead = await _reviewable(db, ctx, set_id, lock=True)
    note = f"rejected by reviewer: {reason.strip()}" if reason.strip() else "rejected by reviewer"
    await transition(db, lead, LeadStatus.REJECTED, note[:500], ctx.actor)
    audit.record(
        db,
        ctx,
        "message_set.rejected",
        target_type="message_set",
        target_id=message_set.id,
        details={"lead_id": str(lead.id), "version": message_set.version},
    )
    await db.commit()
    await db.refresh(lead)  # updated_at is set by the database
    return lead


async def edit(
    db: AsyncSession,
    ctx: TenantContext,
    set_id: UUID,
    variables: dict[str, str],
    *,
    llm: LLMClient | None = None,
) -> MessageSet:
    """Save edited variables as a new version, re-checked by QA."""
    message_set, lead = await _reviewable(db, ctx, set_id)
    cleaned = {k: v.strip() for k, v in variables.items()}
    if set(cleaned) != set(message_set.variables):
        raise Unprocessable(
            "Send exactly these variables: " + ", ".join(sorted(message_set.variables))
        )
    if any(len(v) > MAX_TEXT for v in cleaned.values()):
        raise Unprocessable(f"Each message must be at most {MAX_TEXT} characters")
    client = await db.get(Client, ctx.client_id)
    assert client is not None
    writing_ctx = await load_context(db, client, lead)
    if writing_ctx is None:
        raise Conflict("This lead has no research brief")
    base_version = message_set.version
    await db.commit()  # end the read transaction before the LLM call

    try:
        # A person's edit is checked, never rewritten (no trim, no sentence fixes).
        outcome = await check(
            writing_ctx, cleaned, DbCostTracker(ctx.client_id, lead.id), llm, fix=False
        )
        result = outcome.result
    except LLMError as exc:
        raise UpstreamUnavailable("QA is unavailable right now; try again shortly") from exc

    new = MessageSet(
        id=uuid4(),
        client_id=ctx.client_id,
        lead_id=lead.id,
        version=base_version + 1,
        variables=cleaned,
        qa_result=result.model_dump(mode="json"),
        qa_passed=result.passed,
        angles=message_set.angles,
        created_by=ctx.actor,
    )
    db.add(new)
    audit.record(
        db,
        ctx,
        "message_set.edited",
        target_type="message_set",
        target_id=new.id,
        details={"lead_id": str(lead.id), "version": new.version, "qa_passed": result.passed},
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise Conflict("Someone else saved a newer version; reload") from exc
    return new
