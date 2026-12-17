"""POST /webhooks/instantly/{client_id}."""

from fastapi import APIRouter

router = APIRouter(prefix="/instantly", tags=["webhooks"])
