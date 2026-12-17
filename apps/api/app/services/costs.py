"""Cost recording and aggregation (ADM-02, NFR-07).

``DbCostTracker`` is the production ``CostTracker``: each OpenAI call's cost is
written in its own short transaction as soon as the call returns, so spend is kept
even if the task that made the call fails afterwards.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm.costs import CostEntry
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.cost_record import CostRecord
from app.models.enums import CostKind


class DbCostTracker:
    """Writes cost entries to ``cost_records`` for one client (and optionally one lead)."""

    def __init__(self, client_id: uuid.UUID, lead_id: uuid.UUID | None = None) -> None:
        self.client_id = client_id
        self.lead_id = lead_id

    async def record(self, entries: Sequence[CostEntry]) -> None:
        if not entries:
            return
        async with client_session(self.client_id) as db:
            db.add_all(
                CostRecord(
                    client_id=self.client_id,
                    lead_id=self.lead_id,
                    kind=e.kind,
                    quantity=e.quantity,
                    cost_usd=e.cost_usd,
                    model=e.model,
                )
                for e in entries
            )
            await db.commit()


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
