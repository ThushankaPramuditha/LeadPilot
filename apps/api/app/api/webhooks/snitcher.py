"""POST /webhooks/snitcher/{client_id}: companies seen on the client's website.

Signed by Snitcher (``Signature``: HMAC-SHA256 of the body with the client's Snitcher
secret). Anything unsigned, wrongly signed or for an unknown client is 401. The work
(lead search, paid) runs in a task; if it cannot be queued the answer is 503, so
Snitcher retries the delivery.
"""

import json
import logging
from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.webhooks.common import WebhookAck
from app.core.db import client_session
from app.core.errors import DomainError, PayloadTooLarge, Unauthenticated
from app.models.enums import IntegrationProvider
from app.models.integration import Integration
from app.providers import factory
from app.providers.factory import Credential
from app.providers.visitors.snitcher import SIGNATURE_HEADER, parse_visits
from app.services.webhook_intake import MAX_BODY

log = logging.getLogger(__name__)

router = APIRouter(prefix="/snitcher", tags=["webhooks"])


async def _verified(client_id: UUID, body: bytes, signature: str | None) -> bool:
    async with client_session(client_id) as db:
        row = await db.scalar(
            select(Integration).where(
                Integration.client_id == client_id,
                Integration.provider == IntegrationProvider.SNITCHER,
            )
        )
    if row is None:
        return False
    return factory.snitcher_for(Credential.of_integration(row)).verify(body, signature)


@router.post("/{client_id}", response_model=WebhookAck)
async def snitcher_webhook(client_id: UUID, request: Request) -> Any:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise PayloadTooLarge("Webhook body too large")
    if not await _verified(client_id, body, request.headers.get(SIGNATURE_HEADER)):
        raise Unauthenticated("Invalid webhook signature")
    try:
        payload = json.loads(body)
    except ValueError:
        raise DomainError("Body is not JSON") from None
    if not isinstance(payload, dict):
        raise DomainError("Body must be a JSON object")
    visits = parse_visits(payload)
    if not visits:
        return WebhookAck(status="ignored")

    from app.tasks.visitors import handle_visits

    items = [{**asdict(v), "seen_at": v.seen_at.isoformat() if v.seen_at else None} for v in visits]
    try:
        handle_visits.apply_async((str(client_id), items), retry=False)
    except Exception as exc:  # noqa: BLE001 - tell Snitcher to retry
        log.warning("could not queue website visits client=%s: %s", client_id, type(exc).__name__)
        return JSONResponse({"detail": "try again later"}, status_code=503)
    log.info("website visits queued client=%s companies=%d", client_id, len(visits))
    return WebhookAck(status="accepted")
