"""GET /integrations, PUT /integrations/{provider}, GET /integrations/{provider}/campaigns.

Keys are write-only: accepted on PUT, never returned (SEC-02).
"""

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantContext, TenantDB
from app.models.enums import IntegrationProvider
from app.models.integration import Integration
from app.schemas.integration import CampaignOut, IntegrationOut, IntegrationSave, IntegrationSaved
from app.services import integrations as integrations_service

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _out(ctx: TenantContext, integration: Integration) -> IntegrationOut:
    return IntegrationOut(
        provider=integration.provider,
        status=integration.status,
        updated_at=integration.updated_at,
        webhook_url=integrations_service.webhook_url(ctx, integration.provider),
        has_webhook_secret=integration.webhook_secret_hash is not None,
    )


@router.get("", response_model=list[IntegrationOut])
async def list_integrations(ctx: Tenant, db: TenantDB) -> list[IntegrationOut]:
    return [_out(ctx, i) for i in await integrations_service.list_integrations(db, ctx)]


@router.put("/{provider}", response_model=IntegrationSaved)
async def save_integration(
    provider: IntegrationProvider, body: IntegrationSave, ctx: AdminTenant, db: TenantDB
) -> IntegrationSaved:
    """Validates the key with the provider, then stores it encrypted."""
    result = await integrations_service.save_integration(db, ctx, provider, body.api_key)
    return IntegrationSaved(
        **_out(ctx, result.integration).model_dump(), webhook_secret=result.webhook_secret
    )


@router.get("/{provider}/campaigns", response_model=list[CampaignOut])
async def list_campaigns(
    provider: IntegrationProvider, ctx: Tenant, db: TenantDB
) -> list[CampaignOut]:
    campaigns = await integrations_service.list_campaigns(db, ctx, provider)
    return [CampaignOut.model_validate(c.model_dump()) for c in campaigns]
