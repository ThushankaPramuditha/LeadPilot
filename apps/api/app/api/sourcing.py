"""POST /sourcing/run: look for new leads now, outside the daily job (SRC-01)."""

from fastapi import APIRouter

from app.api.queueing import queue_checks
from app.core.db import tenant_session
from app.core.errors import Unprocessable
from app.core.tenancy import AdminTenant
from app.models.client import Client
from app.models.enums import ClientMode
from app.schemas.sourcing import SourcingRunIn, SourcingRunOut
from app.services.sourcing import run_sourcing

router = APIRouter(prefix="/sourcing", tags=["sourcing"])


@router.post("/run", response_model=SourcingRunOut)
async def run(body: SourcingRunIn, ctx: AdminTenant) -> SourcingRunOut:
    """Search for up to `limit` new leads matching the profile, now (Copilot only:
    Autopilot finds leads on its own). Spends data credits (about one per new person)
    and checks the monthly budget first. Leads found count toward today's quota, so the
    daily job then finds that many fewer. Can take up to a minute."""
    async with tenant_session(ctx) as db:
        client = await db.get(Client, ctx.client_id)
    if client is not None and client.mode == ClientMode.AUTOPILOT:
        raise Unprocessable("Finding leads by hand is part of Copilot; Autopilot finds them daily")
    result = await run_sourcing(ctx.client_id, limit=body.limit)
    queued = queue_checks(str(ctx.client_id)) if result.created_ids else False
    return SourcingRunOut(
        requested=result.requested,
        created=result.created,
        duplicates=result.duplicates,
        credits_used=result.credits_used,
        skipped=result.skipped,
        error=result.error,
        checks_queued=queued,
        lead_ids=result.created_ids,
    )
