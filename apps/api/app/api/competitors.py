"""Competitors found by AI from the client's profile; their post engagers become leads.

GET lists them, DELETE removes a wrong one for good, POST /refresh looks again now.
Nobody has to add competitors: the weekly job finds them.
"""

import uuid

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.api.queueing import queue_competitors
from app.core import audit
from app.core.db import tenant_session
from app.core.errors import NotFound
from app.core.tenancy import AdminTenant, Tenant
from app.models.client import Client
from app.models.competitor import Competitor
from app.schemas.competitors import CompetitorOut, CompetitorsOut

router = APIRouter(prefix="/competitors", tags=["competitors"])


async def _overview(ctx: Tenant, *, queued: bool = False) -> CompetitorsOut:
    async with tenant_session(ctx) as db:
        client = await db.get(Client, ctx.client_id)
        rows = await db.scalars(
            select(Competitor)
            .where(Competitor.client_id == ctx.client_id, Competitor.removed.is_(False))
            .order_by(Competitor.paused_reason.is_not(None), Competitor.name)
        )
        return CompetitorsOut(
            competitors=[CompetitorOut.model_validate(r) for r in rows],
            found_at=client.competitors_found_at if client else None,
            engagers_checked_at=client.engagers_checked_at if client else None,
            refresh_queued=queued,
        )


@router.get("", response_model=CompetitorsOut)
async def list_competitors(ctx: Tenant) -> CompetitorsOut:
    return await _overview(ctx)


@router.delete("/{competitor_id}", status_code=204)
async def remove(competitor_id: uuid.UUID, ctx: AdminTenant) -> Response:
    """A wrong competitor (a partner, a namesake): never used or suggested again."""
    async with tenant_session(ctx) as db:
        row = await db.get(Competitor, competitor_id)
        if row is None or row.client_id != ctx.client_id or row.removed:
            raise NotFound("No such competitor")
        row.removed = True
        audit.record(
            db,
            ctx,
            "competitors.removed",
            target_type="competitor",
            target_id=row.id,
            details={"name": row.name},
        )
        await db.commit()
    return Response(status_code=204)


@router.post("/refresh", response_model=CompetitorsOut)
async def refresh(ctx: AdminTenant) -> CompetitorsOut:
    """Look for competitors again now (they are refreshed monthly and on profile edits)."""
    async with tenant_session(ctx) as db:
        client = await db.get(Client, ctx.client_id)
        if client is not None:
            client.competitors_profile_hash = None  # makes the next run look again
            await db.commit()
    return await _overview(ctx, queued=queue_competitors(str(ctx.client_id)))
