"""How well each lead source pays for itself, and the guard that cuts the weak ones.

Every cost row carries the lead source it was spent for (``cost_records.source``):
finding the leads, then every later step on a lead it found (checks, research,
writing). So a source's cost includes the AI work its leads cause, not only the data.

Over the last ``WINDOW_DAYS``, per source: leads found, how many qualified, were
contacted, replied and were interested, and what was spent. From those, the cost per
qualified lead (and per reply, once there are replies).

The guard: a source that has had a fair trial (``MIN_LEADS`` leads in the window) and
costs more than ``CUT_RATIO`` times the best source per qualified lead (or qualified
none while another source did) may spend only ``CUT_SHARE`` of the monthly budget this
month. Its leads are still found and handled up to that share; past it, new paid work
for it stops, and the money goes to the sources that work. Sources the team runs by
hand (CSV uploads, Sales Navigator lists) are never cut. No budget, no cut.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, LeadSourceKind, LeadStatus
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.models.message_set import MessageSet
from app.models.reply import Reply
from app.services.costs import _month_start

WINDOW_DAYS = 30
MIN_LEADS = 30  # a fair trial before a source is judged
CUT_RATIO = Decimal(3)  # cut when a qualified lead costs over 3x the best source's
CUT_SHARE = Decimal("0.10")  # a cut source may spend 10% of the monthly budget
MANUAL = frozenset({LeadSourceKind.CSV, LeadSourceKind.SALES_NAV})
ORDER = (
    LeadSourceKind.APOLLO,
    LeadSourceKind.LOOPSTER,
    LeadSourceKind.HIRING,
    LeadSourceKind.WEBSITE_VISITORS,
    LeadSourceKind.COMPETITOR_ENGAGEMENT,
    LeadSourceKind.SALES_NAV,
    LeadSourceKind.CSV,
)
# Credits priced from a setting (APOLLO_/VAYNE_USD_PER_CREDIT) but recorded at $0: the
# setting is missing, so the source's cost is understated. Other providers report what
# each call really cost, and a lookup that found nothing is often free.
_UNPRICED = (
    (CostRecord.kind == CostKind.DATA_CREDIT)
    & (CostRecord.cost_usd == 0)
    & CostRecord.model.in_(("apollo", "vayne"))
)


@dataclass
class SourceStats:
    source: LeadSourceKind
    leads: int = 0
    qualified: int = 0
    contacted: int = 0
    replied: int = 0
    interested: int = 0
    spend: Decimal = Decimal(0)  # last WINDOW_DAYS
    spend_month: Decimal = Decimal(0)  # since the 1st, what a cut is measured against
    unpriced_credits: int = 0
    cut_reason: str | None = None
    cap_usd: Decimal | None = None  # this month's limit when cut

    @property
    def cost_per_qualified(self) -> Decimal | None:
        return self.spend / self.qualified if self.qualified else None

    @property
    def cost_per_reply(self) -> Decimal | None:
        return self.spend / self.replied if self.replied else None

    @property
    def judged(self) -> bool:
        return self.leads >= MIN_LEADS and self.spend > 0


@dataclass
class SourceReport:
    window_days: int
    sources: list[SourceStats]
    other_spend: Decimal  # last WINDOW_DAYS, work that serves no single source
    best: LeadSourceKind | None
    budget: Decimal | None


async def _counts(db: AsyncSession, client_id: UUID, since: datetime) -> dict[str, dict[str, int]]:
    cohort = (
        select(Lead.id, Lead.source)
        .where(Lead.client_id == client_id, Lead.created_at >= since)
        .subquery()
    )
    out: dict[str, dict[str, int]] = {}

    def put(key: str, rows) -> None:  # type: ignore[no-untyped-def]
        for source, n in rows:
            out.setdefault(source, {})[key] = int(n)

    put(
        "leads",
        await db.execute(select(cohort.c.source, func.count()).group_by(cohort.c.source)),
    )
    for key, status in (("qualified", LeadStatus.QUALIFIED), ("interested", LeadStatus.INTERESTED)):
        put(
            key,
            await db.execute(
                select(cohort.c.source, func.count(func.distinct(LeadStatusHistory.lead_id)))
                .join(LeadStatusHistory, LeadStatusHistory.lead_id == cohort.c.id)
                .where(LeadStatusHistory.to_status == status)
                .group_by(cohort.c.source)
            ),
        )
    put(
        "contacted",
        await db.execute(
            select(cohort.c.source, func.count(func.distinct(MessageSet.lead_id)))
            .join(MessageSet, MessageSet.lead_id == cohort.c.id)
            .where(
                or_(
                    MessageSet.pushed_linkedin_at.is_not(None),
                    MessageSet.pushed_email_at.is_not(None),
                )
            )
            .group_by(cohort.c.source)
        ),
    )
    put(
        "replied",
        await db.execute(
            select(cohort.c.source, func.count(func.distinct(Reply.lead_id)))
            .join(Reply, Reply.lead_id == cohort.c.id)
            .group_by(cohort.c.source)
        ),
    )
    return out


async def _spend(
    db: AsyncSession, client_id: UUID, since: datetime
) -> dict[LeadSourceKind | None, tuple[Decimal, int]]:
    rows = await db.execute(
        select(
            CostRecord.source,
            func.sum(CostRecord.cost_usd),
            func.coalesce(func.sum(CostRecord.quantity).filter(_UNPRICED), 0),
        )
        .where(CostRecord.client_id == client_id, CostRecord.created_at >= since)
        .group_by(CostRecord.source)
    )
    return {source: (total or Decimal(0), int(unpriced)) for source, total, unpriced in rows}


def judge(stats: list[SourceStats], budget: Decimal | None) -> LeadSourceKind | None:
    """Mark the sources to cut (``cut_reason``, ``cap_usd``); returns the best source."""
    rated = [s for s in stats if s.judged and s.cost_per_qualified is not None]
    if not rated:
        return None
    best = min(rated, key=lambda s: s.cost_per_qualified or Decimal(0))
    best_cost = best.cost_per_qualified or Decimal(0)
    for s in stats:
        if s.source in MANUAL or not s.judged or s is best:
            continue
        cost = s.cost_per_qualified
        if cost is None:
            s.cut_reason = f"none of its {s.leads} leads qualified"
        elif cost > best_cost * CUT_RATIO:
            times = cost / best_cost if best_cost else None
            s.cut_reason = f"a qualified lead costs ${cost:.2f}" + (
                f", {times:.0f}x the best source" if times else ""
            )
        if s.cut_reason and budget is not None:
            s.cap_usd = (budget * CUT_SHARE).quantize(Decimal("0.01"))
    return best.source


async def report(db: AsyncSession, client: Client, now: datetime | None = None) -> SourceReport:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=WINDOW_DAYS)
    counts = await _counts(db, client.id, since)
    spend = await _spend(db, client.id, since)
    month = await _spend(db, client.id, _month_start(now))
    stats = []
    for source in ORDER:
        c = counts.get(source.value, {})
        total, unpriced = spend.get(source, (Decimal(0), 0))
        s = SourceStats(
            source=source,
            leads=c.get("leads", 0),
            qualified=c.get("qualified", 0),
            contacted=c.get("contacted", 0),
            replied=c.get("replied", 0),
            interested=c.get("interested", 0),
            spend=total,
            spend_month=month.get(source, (Decimal(0), 0))[0],
            unpriced_credits=unpriced,
        )
        if s.leads or s.spend or s.spend_month:
            stats.append(s)
    best = judge(stats, client.monthly_budget_usd)
    return SourceReport(
        window_days=WINDOW_DAYS,
        sources=stats,
        other_spend=spend.get(None, (Decimal(0), 0))[0],
        best=best,
        budget=client.monthly_budget_usd,
    )


async def source_capped(
    db: AsyncSession, client: Client, source: LeadSourceKind, now: datetime | None = None
) -> str | None:
    """Why paid work for ``source`` must wait (it was cut and used its share), or None."""
    if client.monthly_budget_usd is None or source in MANUAL:
        return None
    for s in (await report(db, client, now)).sources:
        if s.source == source and s.cap_usd is not None and s.spend_month >= s.cap_usd:
            return f"this source's share of the budget is used up ({s.cut_reason})"
    return None
