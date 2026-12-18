"""Receive a provider webhook (§10.5, WHK-01–03): verify, normalise, store once.

1. The client's integration for that provider must exist and the presented secret
   must match its stored hash (constant time). Anything else is 401, with the same
   answer for an unknown client, so the endpoint reveals nothing.
2. The body must be a JSON object; it is normalised by the provider's parser.
3. ``INSERT … ON CONFLICT (dedupe_key) DO NOTHING``: a repeated delivery is a no-op.

Processing (``orchestrator.stop``) happens in a task, so the provider gets its 200
at once.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.crypto import verify_webhook_secret
from app.core.db import client_session
from app.core.errors import DomainError, PayloadTooLarge, Unauthenticated
from app.models.enums import IntegrationProvider
from app.models.integration import Integration
from app.models.webhook_event import WebhookEvent
from app.services.webhook_processing import parse

MAX_BODY = 512 * 1024


@dataclass(frozen=True)
class Received:
    event_id: UUID | None  # None: a duplicate of an event already stored
    kind: str


def dedupe_key(provider: IntegrationProvider, client_id: UUID, basis: str) -> str:
    return hashlib.sha256(f"{provider.value}|{client_id}|{basis}".encode()).hexdigest()


async def receive(
    client_id: UUID, provider: IntegrationProvider, secret: str | None, body: bytes
) -> Received:
    if len(body) > MAX_BODY:
        raise PayloadTooLarge("Webhook body too large")
    async with client_session(client_id) as db:
        stored_hash = await db.scalar(
            select(Integration.webhook_secret_hash).where(
                Integration.client_id == client_id, Integration.provider == provider
            )
        )
        if not secret or not stored_hash or not verify_webhook_secret(secret, stored_hash):
            raise Unauthenticated("Invalid webhook secret")

        try:
            payload: Any = json.loads(body)
        except ValueError:
            raise DomainError("Body is not JSON") from None
        if not isinstance(payload, dict):
            raise DomainError("Body must be a JSON object")
        event = parse(provider, payload)

        event_id = await db.scalar(
            insert(WebhookEvent)
            .values(
                client_id=client_id,
                provider=provider,
                event_type=event.event_type[:100],
                kind=event.kind,
                dedupe_key=dedupe_key(provider, client_id, event.dedupe_basis),
                payload=payload,
            )
            .on_conflict_do_nothing(index_elements=["dedupe_key"])
            .returning(WebhookEvent.id)
        )
        await db.commit()
    return Received(event_id, event.kind)
