"""Lead queries for the leads list and detail views."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.core.tenancy import TenantContext
from app.models.enums import Channel, LeadSourceKind, LeadStatus
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.models.message_set import MessageSet
from app.models.research_brief import ResearchBriefRecord


@dataclass(frozen=True)
class LeadFilters:
    status: Sequence[LeadStatus] = ()
    min_score: int | None = None
    source: LeadSourceKind | None = None
    channel: Channel | None = None  # leads reachable on this channel
    q: str | None = None  # text search: name, title, company, domain, email


def _apply_filters(query: Select[Lead], f: LeadFilters) -> Select[Lead]:
    if f.status:
        query = query.where(Lead.status.in_(f.status))
    if f.min_score is not None:
        query = query.where(Lead.icp_score >= f.min_score)
    if f.source is not None:
        query = query.where(Lead.source == f.source)
    if f.channel == Channel.EMAIL:
        query = query.where(Lead.email.is_not(None))
    elif f.channel == Channel.LINKEDIN:
        query = query.where(Lead.linkedin_url.is_not(None))
    if f.q and f.q.strip():
        query = query.where(_matches(f.q.strip()))
    return query


def _matches(text: str) -> Any:
    """Case-insensitive substring match; % and _ in the text are literal."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    full_name = func.concat_ws(" ", Lead.first_name, Lead.last_name)
    columns = (
        full_name,
        Lead.title,
        Lead.company_name,
        Lead.company_domain,
        Lead.email,
    )
    return or_(*(col.ilike(pattern, escape="\\") for col in columns))


async def list_leads(
    db: AsyncSession, ctx: TenantContext, filters: LeadFilters, *, limit: int, offset: int
) -> tuple[Sequence[Lead], int]:
    base = _apply_filters(select(Lead).where(Lead.client_id == ctx.client_id), filters)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await db.scalars(
        base.order_by(Lead.created_at.desc(), Lead.id).limit(limit).offset(offset)
    )
    return rows.all(), total


async def get_lead(
    db: AsyncSession, ctx: TenantContext, lead_id: uuid.UUID
) -> tuple[Lead, Sequence[LeadStatusHistory], ResearchBriefRecord | None]:
    lead = await db.scalar(select(Lead).where(Lead.id == lead_id, Lead.client_id == ctx.client_id))
    if lead is None:
        raise NotFound("Lead not found")
    history = await db.scalars(
        select(LeadStatusHistory)
        .where(LeadStatusHistory.lead_id == lead.id, LeadStatusHistory.client_id == ctx.client_id)
        .order_by(LeadStatusHistory.created_at, LeadStatusHistory.id)
    )
    brief = await db.scalar(
        select(ResearchBriefRecord).where(
            ResearchBriefRecord.lead_id == lead.id, ResearchBriefRecord.client_id == ctx.client_id
        )
    )
    return lead, history.all(), brief


# ---------------------------------------------------------------- pipeline progress

# Where a lead is in the pipeline, for the progress view (in order; `rejected` aside).
STAGES = ("checking", "researching", "writing", "review", "approved", "sent", "rejected")
MAX_PROGRESS_IDS = 1000
MAX_PROGRESS_ROWS = 100

_STAGE_BY_STATUS: dict[LeadStatus, str] = {
    LeadStatus.NEW: "checking",
    LeadStatus.VERIFIED: "checking",
    LeadStatus.QUALIFIED: "researching",
    LeadStatus.APPROVED: "approved",
    LeadStatus.IN_SEQUENCE: "sent",
    LeadStatus.REPLIED: "sent",
    LeadStatus.INTERESTED: "sent",
    LeadStatus.NOT_NOW: "sent",
    LeadStatus.CLOSED: "sent",
    LeadStatus.REJECTED: "rejected",
}


def stage_of(status: LeadStatus, has_messages: bool) -> str:
    """`researched` splits on whether messages are written yet (writing → review)."""
    if status == LeadStatus.RESEARCHED:
        return "review" if has_messages else "writing"
    return _STAGE_BY_STATUS[status]


@dataclass
class LeadProgress:
    lead: Lead
    stage: str


async def progress(
    db: AsyncSession, ctx: TenantContext, lead_ids: Sequence[uuid.UUID]
) -> tuple[dict[str, int], list[LeadProgress]]:
    """Stage counts for a batch of the client's leads, and the first rows of it (in the
    order given). Ids of other clients' leads are ignored."""
    has_messages = (
        select(MessageSet.id)
        .where(MessageSet.lead_id == Lead.id, MessageSet.client_id == ctx.client_id)
        .exists()
    )
    rows = await db.execute(
        select(Lead, has_messages).where(
            Lead.client_id == ctx.client_id, Lead.id.in_(list(lead_ids))
        )
    )
    found = {
        lead.id: LeadProgress(lead, stage_of(lead.status, bool(written))) for lead, written in rows
    }
    counts = dict.fromkeys(STAGES, 0)
    for item in found.values():
        counts[item.stage] += 1
    ordered = [found[i] for i in dict.fromkeys(lead_ids) if i in found]
    return counts, ordered[:MAX_PROGRESS_ROWS]
