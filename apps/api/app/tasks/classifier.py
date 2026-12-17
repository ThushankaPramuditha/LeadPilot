"""Reply classification and interested-alert tasks (§8.5, §10.6)."""

from uuid import UUID

from app.services.alerts import alert_interested
from app.services.replies import classify
from app.tasks import run
from app.worker import celery_app


@celery_app.task(name="app.tasks.classifier.classify_reply")
def classify_reply(client_id: str, reply_id: str) -> dict[str, str | None]:
    result = run(classify(UUID(client_id), UUID(reply_id)))
    return {"outcome": result.outcome, "label": result.label, "detail": result.detail}


@celery_app.task(name="app.tasks.classifier.send_alert")
def send_alert(client_id: str, reply_id: str) -> dict[str, object]:
    result = run(alert_interested(UUID(client_id), UUID(reply_id)))
    return {"outcome": result.outcome, "sent": result.sent, "failed": result.failed}
