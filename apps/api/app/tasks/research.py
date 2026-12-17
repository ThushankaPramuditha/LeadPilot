"""Research task: one `qualified` lead → brief (or rejected on a do-not-contact flag)."""

from uuid import UUID

from app.services.research import research_lead as research_service
from app.tasks import run
from app.tasks.writing import write_messages
from app.worker import celery_app


@celery_app.task(name="app.tasks.research.research_lead")
def research_lead(client_id: str, lead_id: str) -> dict[str, str | None]:
    result = run(research_service(UUID(client_id), UUID(lead_id)))
    if result.outcome == "researched":
        write_messages.delay(client_id, lead_id)
    return {"outcome": result.outcome, "reason": result.reason}
