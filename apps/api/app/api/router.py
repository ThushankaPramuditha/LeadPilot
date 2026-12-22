"""Aggregates all /api/v1 routers."""

from fastapi import APIRouter, Depends

from app.api import (
    admin,
    campaign_mappings,
    client,
    competitors,
    integrations,
    leads,
    me,
    onboarding,
    replies,
    reports,
    review,
    sales_nav,
    sending,
    sourcing,
    uploads,
    users,
)
from app.core.tenancy import get_tenant

# Every /api/v1 route requires an authenticated tenant; routes add their own deps on top.
api_router = APIRouter(dependencies=[Depends(get_tenant)])
api_router.include_router(onboarding.router)
api_router.include_router(client.router)
api_router.include_router(integrations.router)
api_router.include_router(campaign_mappings.router)
api_router.include_router(uploads.router)
api_router.include_router(leads.router)
api_router.include_router(review.router)
api_router.include_router(sending.router)
api_router.include_router(sourcing.router)
api_router.include_router(sales_nav.router)
api_router.include_router(competitors.router)
api_router.include_router(replies.router)
api_router.include_router(reports.router)
api_router.include_router(users.router)
api_router.include_router(me.router)
api_router.include_router(admin.router)
