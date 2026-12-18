"""Push task: send a client's due approved leads to HeyReach / Instantly (§10.3)."""

from uuid import UUID

from app.orchestrator.push import push_client as push_service
from app.tasks import run
from app.worker import celery_app


@celery_app.task(name="app.tasks.push.push_client")
def push_client(client_id: str) -> dict[str, object]:
    result = run(push_service(UUID(client_id)))
    return {
        "pushed": result.pushed,
        "failed": result.failed,
        "suppressed": result.suppressed,
        "waiting": result.waiting,
    }
