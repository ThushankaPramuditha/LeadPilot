"""process_webhook_event task (§10.5); a stored reply is then classified (§10.6)."""

from uuid import UUID

from app.orchestrator.stop import process_webhook_event as process_service
from app.services.replies import replies_for_event
from app.tasks import run
from app.tasks.classifier import classify_reply
from app.worker import celery_app


@celery_app.task(name="app.tasks.webhooks.process_webhook_event")
def process_webhook_event(client_id: str, event_id: str) -> dict[str, str | None]:
    result = run(process_service(UUID(client_id), UUID(event_id)))
    # The reply is stored in the first phase, whether or not the stop then worked.
    for reply_id in run(replies_for_event(UUID(client_id), UUID(event_id))):
        classify_reply.delay(client_id, str(reply_id))
    return {"outcome": result.outcome, "error": result.error}
