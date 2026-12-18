"""Interested-lead report, its CSV export, and the dashboard summary (RPT-01–03).

Every query filters on the tenant's ``client_id`` as well as relying on RLS.
"""

import csv
import io
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.enums import Channel, LeadStatus
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.models.message_set import MessageSet
from app.models.reply import Reply
from app.services import review
from app.services.costs import _month_start, month_to_date_spend
from app.services.exports import _cell
from app.services.sending import pending

MAX_EXPORT_ROWS = 5000


# ---------------------------------------------------------------- interested report


@dataclass
class InterestedRow:
    lead: Lead
    reply: Reply | None  # the latest reply classified interested


async def interested(
    db: AsyncSession, ctx: TenantContext, *, limit: int, offset: int | None = 0
) -> tuple[list[InterestedRow], int]:
    """`interested` leads, most recent reply first."""
    latest = (
        select(Reply.id, Reply.lead_id, Reply.received_at)
        .where(Reply.client_id == ctx.client_id, Reply.classification == "interested")
        .order_by(Reply.lead_id, Reply.received_at.desc())
        .ext(distinct_on(Reply.lead_id))
        .subquery()
    )
    conditions = (Lead.client_id == ctx.client_id, Lead.status == LeadStatus.INTERESTED)
    total = await db.scalar(select(func.count()).select_from(Lead).where(*conditions)) or 0
    query = (
        select(Lead, Reply)
        .outerjoin(latest, latest.c.lead_id == Lead.id)
        .outerjoin(Reply, Reply.id == latest.c.id)
        .where(*conditions)
        .order_by(latest.c.received_at.desc().nulls_last(), Lead.id)
        .limit(limit)
    )
    if offset:
        query = query.offset(offset)
    rows = await db.execute(query)
    return [InterestedRow(lead, reply) for lead, reply in rows], total


CSV_COLUMNS = (
    "first_name",
    "last_name",
    "title",
    "company_name",
    "company_domain",
    "email",
    "linkedin_url",
    "replied_on",
    "replied_at",
    "summary",
    "reply",
)


async def export_interested(db: AsyncSession, ctx: TenantContext) -> tuple[str, int]:
    rows, _ = await interested(db, ctx, limit=MAX_EXPORT_ROWS, offset=None)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        lead, reply = row.lead, row.reply
        values = {name: getattr(lead, name) for name in CSV_COLUMNS[:7]}
        if reply is not None:
            values |= {
                "replied_on": reply.channel.value,
                "replied_at": reply.received_at.isoformat(),
                "summary": reply.summary,
                "reply": reply.text,
            }
        writer.writerow([_cell(values.get(name)) for name in CSV_COLUMNS])
    audit.record(
        db,
        ctx,
        "leads.exported",
        target_type="client",
        target_id=ctx.client_id,
        details={"report": "interested", "leads": len(rows)},
    )
    await db.commit()
    return out.getvalue(), len(rows)


# ---------------------------------------------------------------- dashboard

MAX_WEEKS = 52


@dataclass
class WeekReplies:
    week_start: date  # Monday, UTC
    replies: int
    interested: int  # replies classified interested


async def replies_by_week(
    db: AsyncSession, ctx: TenantContext, *, weeks: int, now: datetime | None = None
) -> list[WeekReplies]:
    """Replies received per ISO week (UTC) for the last `weeks` weeks, oldest first,
    weeks without replies included as zero."""
    now = now or datetime.now(UTC)
    this_week = now.astimezone(UTC).date() - timedelta(days=now.astimezone(UTC).weekday())
    first = this_week - timedelta(weeks=weeks - 1)
    week = func.date_trunc("week", func.timezone("UTC", Reply.received_at)).label("week")
    rows = await db.execute(
        select(
            week,
            func.count(),
            func.count().filter(Reply.classification == "interested"),
        )
        .where(
            Reply.client_id == ctx.client_id,
            Reply.received_at >= datetime.combine(first, datetime.min.time(), UTC),
        )
        .group_by(week)
    )
    counts = {start.date(): (n, hot) for start, n, hot in rows}
    series = []
    for i in range(weeks):
        start = first + timedelta(weeks=i)
        n, hot = counts.get(start, (0, 0))
        series.append(WeekReplies(start, int(n), int(hot)))
    return series


@dataclass
class Summary:
    funnel: dict[str, int]
    month_start: datetime
    sourced: int
    contacted: int
    replies: int
    interested: int
    reply_rate: float | None  # leads that replied / leads contacted, all time
    spend: dict[str, Decimal]
    spend_total: Decimal
    budget: Decimal | None
    review_queue: int
    replies_to_review: int
    unsent: dict[str, int]


def _sent(since: datetime | None = None) -> Any:
    li, em = MessageSet.pushed_linkedin_at, MessageSet.pushed_email_at
    if since is None:
        return or_(li.is_not(None), em.is_not(None))
    return or_(li >= since, em >= since)


async def summary(db: AsyncSession, ctx: TenantContext, now: datetime | None = None) -> Summary:
    now = now or datetime.now(UTC)
    start = _month_start(now)
    cid = ctx.client_id

    funnel = {s.value: 0 for s in LeadStatus}
    for status, n in await db.execute(
        select(Lead.status, func.count()).where(Lead.client_id == cid).group_by(Lead.status)
    ):
        funnel[status.value] = n

    async def count(query: Any) -> int:
        return int(await db.scalar(query) or 0)

    sourced = await count(
        select(func.count())
        .select_from(Lead)
        .where(Lead.client_id == cid, Lead.created_at >= start)
    )
    contacted_month = await count(
        select(func.count(func.distinct(MessageSet.lead_id))).where(
            MessageSet.client_id == cid, _sent(start)
        )
    )
    replies = await count(
        select(func.count())
        .select_from(Reply)
        .where(Reply.client_id == cid, Reply.received_at >= start)
    )
    interested = await count(
        select(func.count(func.distinct(LeadStatusHistory.lead_id))).where(
            LeadStatusHistory.client_id == cid,
            LeadStatusHistory.to_status == LeadStatus.INTERESTED,
            LeadStatusHistory.created_at >= start,
        )
    )
    contacted_ever = await count(
        select(func.count(func.distinct(MessageSet.lead_id))).where(
            MessageSet.client_id == cid, _sent()
        )
    )
    replied_ever = await count(
        select(func.count(func.distinct(Reply.lead_id))).where(Reply.client_id == cid)
    )

    spend = {k.value: v for k, v in (await month_to_date_spend(db, ctx, now)).items()}
    client = await db.get(Client, cid)
    _, review_queue = await review.list_queue(db, ctx, limit=1, offset=0)
    replies_to_review = await count(
        select(func.count())
        .select_from(Reply)
        .where(Reply.client_id == cid, Reply.needs_review.is_(True))
    )
    unsent = {
        channel.value: await count(
            select(func.count())
            .select_from(MessageSet)
            .join(Lead, Lead.id == MessageSet.lead_id)
            .where(*pending(cid, channel))
        )
        for channel in Channel
    }

    return Summary(
        funnel=funnel,
        month_start=start,
        sourced=sourced,
        contacted=contacted_month,
        replies=replies,
        interested=interested,
        reply_rate=round(replied_ever / contacted_ever, 4) if contacted_ever else None,
        spend=spend,
        spend_total=sum(spend.values(), Decimal(0)),
        budget=client.monthly_budget_usd if client else None,
        review_queue=review_queue,
        replies_to_review=replies_to_review,
        unsent=unsent,
    )
