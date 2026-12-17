"""Sourcing task per client (SRC-01–05): pull new leads, then validate them."""

from uuid import UUID

from app.services.sourcing import run_sourcing
from app.services.validation import validate_leads
from app.tasks import run
from app.tasks.research import research_lead
from app.worker import celery_app


@celery_app.task(name="app.tasks.sourcing.source_client")
def source_client(client_id: str) -> dict[str, object]:
    async def go() -> dict[str, object]:
        sourced = await run_sourcing(UUID(client_id))
        validated = None
        if sourced.created_ids:
            validated = await validate_leads(
                UUID(client_id), sourced.created_ids, limit=len(sourced.created_ids)
            )
        for lead_id in validated.qualified_ids if validated else []:
            research_lead.delay(client_id, str(lead_id))
        return {
            "created": sourced.created,
            "skipped": sourced.skipped,
            "error": sourced.error,
            "qualified": validated.qualified if validated else 0,
        }

    return run(go())
