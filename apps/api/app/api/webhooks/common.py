"""Shared webhook handler (§10.5, WHK-01–03). No JWT: the per-client secret is the
credential, presented as the ``X-Webhook-Secret`` header (Instantly: set as a
custom header on the webhook) or the ``token`` query parameter (HeyReach, which
cannot send custom headers). The access log redacts ``token`` (``core.logging``)."""

import logging
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel

from app.models.enums import IntegrationProvider
from app.services.webhook_intake import receive

log = logging.getLogger(__name__)

SECRET_HEADER = "X-Webhook-Secret"


class WebhookAck(BaseModel):
    status: str  # accepted | duplicate


def enqueue(client_id: UUID, event_id: UUID) -> None:
    """Queue processing; if the broker is down, the stale-event job picks it up."""
    from app.tasks.webhooks import process_webhook_event

    try:
        process_webhook_event.apply_async((str(client_id), str(event_id)), retry=False)
    except Exception as exc:  # noqa: BLE001 - never fail the provider's delivery
        log.warning("could not queue webhook event %s: %s", event_id, type(exc).__name__)


async def handle(provider: IntegrationProvider, client_id: UUID, request: Request) -> WebhookAck:
    secret = request.headers.get(SECRET_HEADER) or request.query_params.get("token")
    received = await receive(client_id, provider, secret, await request.body())
    if received.event_id is None:
        return WebhookAck(status="duplicate")
    log.info(
        "webhook stored client=%s provider=%s kind=%s event=%s",
        client_id,
        provider.value,
        received.kind,
        received.event_id,
    )
    enqueue(client_id, received.event_id)
    return WebhookAck(status="accepted")
