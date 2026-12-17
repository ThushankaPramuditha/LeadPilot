"""POST /webhooks/heyreach/{client_id}?token=<secret>."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.webhooks import common
from app.models.enums import IntegrationProvider

router = APIRouter(prefix="/heyreach", tags=["webhooks"])


@router.post("/{client_id}", response_model=common.WebhookAck)
async def heyreach_webhook(client_id: UUID, request: Request) -> common.WebhookAck:
    return await common.handle(IntegrationProvider.HEYREACH, client_id, request)
