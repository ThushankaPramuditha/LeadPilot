"""Website visitors (Snitcher) per client: new leads at visiting companies, validated."""

from typing import Any
from uuid import UUID

from app.services.validation import validate_leads
from app.services.website_visitors import handle_visits as handle_service
from app.services.website_visitors import visits_from
from app.tasks import run
from app.tasks.research import research_lead
from app.worker import celery_app


@celery_app.task(name="app.tasks.visitors.handle_visits")
def handle_visits(client_id: str, items: list[dict[str, Any]]) -> dict[str, object]:
    async def go() -> dict[str, object]:
        result = await handle_service(UUID(client_id), visits_from(items))
        validated = None
        if result.created_ids:
            validated = await validate_leads(
                UUID(client_id), result.created_ids, limit=len(result.created_ids)
            )
        for lead_id in validated.qualified_ids if validated else []:
            research_lead.delay(client_id, str(lead_id))
        return {
            "companies": result.companies,
            "tagged": result.tagged,
            "created": len(result.created_ids),
            "notes": result.notes,
        }

    return run(go())
