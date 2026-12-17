"""process_webhook_event task (§10.5)."""

from uuid import UUID

from app.orchestrator.stop import process_webhook_event as process_service
from app.tasks import run
from app.worker import celery_app


@celery_app.task(name="app.tasks.webhooks.process_webhook_event")
def process_webhook_event(client_id: str, event_id: str) -> dict[str, str | None]:
    result = run(process_service(UUID(client_id), UUID(event_id)))
    return {"outcome": result.outcome, "error": result.error}
