"""POST /webhooks/heyreach/{client_id}."""

from fastapi import APIRouter

router = APIRouter(prefix="/heyreach", tags=["webhooks"])
