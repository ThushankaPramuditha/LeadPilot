"""Writing task for a researched lead (§10.2): write + QA (trims, sentence fixes, at
most 2 rewrites)."""

from uuid import UUID

from app.services.messages import write_for_lead
from app.tasks import run
from app.tasks.push import push_client
from app.worker import celery_app


@celery_app.task(name="app.tasks.writing.write_messages")
def write_messages(client_id: str, lead_id: str) -> dict[str, str | None]:
    result = run(write_for_lead(UUID(client_id), UUID(lead_id)))
    if result.outcome == "approved":  # autopilot: send now if a tool is connected
        push_client.delay(client_id)
    return {"outcome": result.outcome, "reason": result.reason}
