"""POST /webhooks/instantly/{client_id} with header X-Webhook-Secret."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.webhooks import common
from app.models.enums import IntegrationProvider

router = APIRouter(prefix="/instantly", tags=["webhooks"])


@router.post("/{client_id}", response_model=common.WebhookAck)
async def instantly_webhook(client_id: UUID, request: Request) -> common.WebhookAck:
    return await common.handle(IntegrationProvider.INSTANTLY, client_id, request)
