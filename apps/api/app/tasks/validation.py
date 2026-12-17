"""Validation chain for one client's `new` leads: suppression → verify → score."""

from uuid import UUID

from app.services.validation import validate_leads
from app.tasks import run
from app.tasks.research import research_lead
from app.worker import celery_app


@celery_app.task(name="app.tasks.validation.validate_client")
def validate_client(client_id: str) -> dict[str, int]:
    result = run(validate_leads(UUID(client_id)))
    for lead_id in result.qualified_ids:
        research_lead.delay(client_id, str(lead_id))
    return {
        "verified": result.verified,
        "qualified": result.qualified,
        "rejected": result.rejected,
        "deferred": result.deferred,
    }
