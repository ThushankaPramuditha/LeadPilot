"""POST /sourcing/run: look for new Apollo leads now, outside the daily job (SRC-01)."""

import logging

from fastapi import APIRouter

from app.core.tenancy import AdminTenant
from app.schemas.sourcing import SourcingRunIn, SourcingRunOut
from app.services.sourcing import run_sourcing

router = APIRouter(prefix="/sourcing", tags=["sourcing"])
log = logging.getLogger(__name__)


def _queue_checks(client_id: str) -> bool:
    """Hand new leads to the worker. If the queue is down, the 10-minute
    validate_new_leads job still picks them up."""
    from app.tasks.validation import validate_client

    try:
        validate_client.delay(client_id)
        return True
    except Exception as exc:  # noqa: BLE001 - broker down must not fail the run
        log.warning("could not queue validation client=%s error=%s", client_id, type(exc).__name__)
        return False


@router.post("/run", response_model=SourcingRunOut)
async def run(body: SourcingRunIn, ctx: AdminTenant) -> SourcingRunOut:
    """Search Apollo for up to `limit` new leads matching the profile, now. Spends Apollo
    credits (about one per new person) and checks the monthly budget first. Leads found
    count toward today's quota, so the daily job then finds that many fewer. Can take up
    to a minute."""
    result = await run_sourcing(ctx.client_id, limit=body.limit)
    queued = _queue_checks(str(ctx.client_id)) if result.created_ids else False
    return SourcingRunOut(
        requested=result.requested,
        created=result.created,
        duplicates=result.duplicates,
        credits_used=result.credits_used,
        skipped=result.skipped,
        error=result.error,
        checks_queued=queued,
    )
