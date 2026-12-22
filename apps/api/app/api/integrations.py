"""GET /integrations, PUT /integrations/{provider}, GET /integrations/{provider}/campaigns.

Keys are write-only: accepted on PUT, never returned (SEC-02). Providers managed by
LeadPilot show ``owner: platform``; client admins can only connect Slack.
"""

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantContext, TenantDB
from app.models.enums import IntegrationProvider
from app.schemas.integration import CampaignOut, IntegrationOut, IntegrationSave, IntegrationSaved
from app.services import integrations as integrations_service
from app.services.integrations import ProviderView

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _out(ctx: TenantContext, view: ProviderView) -> IntegrationOut:
    return IntegrationOut(
        provider=view.provider,
        owner=view.owner,
        status=view.status,
        updated_at=view.updated_at,
        # A platform key's webhooks are set up by LeadPilot, not by the client.
        webhook_url=integrations_service.webhook_url(ctx, view.provider)
        if view.owner == "client"
        else None,
        has_webhook_secret=view.has_webhook_secret,
    )


@router.get("", response_model=list[IntegrationOut])
async def list_integrations(ctx: Tenant, db: TenantDB) -> list[IntegrationOut]:
    return [_out(ctx, v) for v in await integrations_service.list_integrations(db, ctx)]


@router.put("/{provider}", response_model=IntegrationSaved)
async def save_integration(
    provider: IntegrationProvider, body: IntegrationSave, ctx: AdminTenant, db: TenantDB
) -> IntegrationSaved:
    """Validates the key with the provider, then stores it encrypted. Client admins can
    connect Slack; the other providers are managed by LeadPilot (403)."""
    result = await integrations_service.save_integration(db, ctx, provider, body.api_key)
    row = result.integration
    view = ProviderView(
        row.provider, "client", row.status, row.updated_at, row.webhook_secret_hash is not None
    )
    return IntegrationSaved(**_out(ctx, view).model_dump(), webhook_secret=result.webhook_secret)


@router.get("/{provider}/campaigns", response_model=list[CampaignOut])
async def list_campaigns(
    provider: IntegrationProvider, ctx: Tenant, db: TenantDB
) -> list[CampaignOut]:
    campaigns = await integrations_service.list_campaigns(db, ctx, provider)
    return [CampaignOut.model_validate(c.model_dump()) for c in campaigns]
