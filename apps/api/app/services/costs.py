"""Cost recording and aggregation (ADM-02, NFR-07).

``DbCostTracker`` is the production ``CostTracker``: each OpenAI call's cost is
written in its own short transaction as soon as the call returns, so spend is kept
even if the task that made the call fails afterwards.
"""

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm.costs import CostEntry
from app.config import get_settings
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, LeadSourceKind
from app.models.lead import Lead

log = logging.getLogger(__name__)


class DbCostTracker:
    """Writes cost entries to ``cost_records`` for one client (and optionally one lead).

    Each row carries the lead source it was spent for: ``source``, or else the lead's.

    For a lead, it also logs a warning the first time the lead's total passes
    MAX_COST_PER_LEAD_USD (the work is not stopped)."""

    def __init__(
        self,
        client_id: uuid.UUID,
        lead_id: uuid.UUID | None = None,
        source: LeadSourceKind | None = None,
    ) -> None:
        self.client_id = client_id
        self.lead_id = lead_id
        self.source = source

    async def record(self, entries: Sequence[CostEntry]) -> None:
        if not entries:
            return
        async with client_session(self.client_id) as db:
            source = self.source
            if source is None and self.lead_id is not None:
                source = await db.scalar(select(Lead.source).where(Lead.id == self.lead_id))
            db.add_all(
                CostRecord(
                    client_id=self.client_id,
                    lead_id=self.lead_id,
                    source=source,
                    kind=e.kind,
                    quantity=e.quantity,
                    cost_usd=e.cost_usd,
                    model=e.model,
                    call=e.call,
                    input_tokens=e.input_tokens,
                    cached_tokens=e.cached_tokens,
                    output_tokens=e.output_tokens,
                )
                for e in entries
            )
            await db.commit()
        if self.lead_id is None:
            return
        # A new session: the tenant setting does not outlive the committed transaction.
        async with client_session(self.client_id) as db:
            total = await lead_spend(db, self.client_id, self.lead_id)
        added = sum((e.cost_usd for e in entries), Decimal(0))
        limit = get_settings().max_cost_per_lead_usd
        if total > limit >= total - added:  # log once, when the total first passes it
            log.warning(
                "lead cost over limit client=%s lead=%s total=$%s limit=$%s",
                self.client_id,
                self.lead_id,
                total,
                limit,
            )


async def lead_spend(db: AsyncSession, client_id: uuid.UUID, lead_id: uuid.UUID) -> Decimal:
    """Everything recorded for one lead (all kinds, all time)."""
    total = await db.scalar(
        select(func.sum(CostRecord.cost_usd)).where(
            CostRecord.client_id == client_id, CostRecord.lead_id == lead_id
        )
    )
    return total or Decimal(0)


def _month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def month_to_date_spend(
    db: AsyncSession, ctx: TenantContext, now: datetime | None = None
) -> dict[CostKind, Decimal]:
    """Spend per kind since the first of the current UTC month."""
    rows = await db.execute(
        select(CostRecord.kind, func.sum(CostRecord.cost_usd))
        .where(
            CostRecord.client_id == ctx.client_id,
            CostRecord.created_at >= _month_start(now),
        )
        .group_by(CostRecord.kind)
    )
    return {kind: total for kind, total in rows}
