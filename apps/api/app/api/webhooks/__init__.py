"""Webhook endpoints: validate secret, store, enqueue (§10.5). No JWT."""

from fastapi import APIRouter

from app.api.webhooks import heyreach, instantly, snitcher

webhook_router = APIRouter()
webhook_router.include_router(heyreach.router)
webhook_router.include_router(instantly.router)
webhook_router.include_router(snitcher.router)
