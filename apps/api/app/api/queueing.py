"""Hand new leads to the worker from a request. Best effort: if the queue is down, the
10-minute validate_new_leads job picks the leads up anyway."""

import logging

log = logging.getLogger(__name__)


def queue_checks(client_id: str) -> bool:
    from app.tasks.validation import validate_client

    try:
        validate_client.delay(client_id)
        return True
    except Exception as exc:  # noqa: BLE001 - a down broker must not fail the request
        log.warning("could not queue validation client=%s error=%s", client_id, type(exc).__name__)
        return False
