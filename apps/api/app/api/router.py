"""Aggregates all /api/v1 routers."""

from fastapi import APIRouter

from app.api import (
    admin,
    campaign_mappings,
    client,
    integrations,
    leads,
    onboarding,
    replies,
    reports,
    review,
    uploads,
    users,
)

api_router = APIRouter()
api_router.include_router(onboarding.router)
api_router.include_router(client.router)
api_router.include_router(integrations.router)
api_router.include_router(campaign_mappings.router)
api_router.include_router(uploads.router)
api_router.include_router(leads.router)
api_router.include_router(review.router)
api_router.include_router(replies.router)
api_router.include_router(reports.router)
api_router.include_router(users.router)
api_router.include_router(admin.router)
