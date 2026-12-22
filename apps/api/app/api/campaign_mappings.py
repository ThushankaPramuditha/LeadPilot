"""GET /campaign-mappings, PUT /campaign-mappings (ONB-06)."""

from collections.abc import Sequence

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.models.campaign_mapping import CampaignMapping
from app.schemas.campaign_mapping import (
    CampaignMappingOut,
    CampaignMappingsOut,
    CampaignMappingsUpdate,
)
from app.services import campaign_mappings as mappings_service

router = APIRouter(prefix="/campaign-mappings", tags=["campaign_mappings"])


def mappings_out(rows: Sequence[CampaignMapping]) -> CampaignMappingsOut:
    return CampaignMappingsOut(
        mappings=[
            CampaignMappingOut(
                channel=r.channel,
                external_campaign_id=r.external_campaign_id,
                external_campaign_name=r.external_campaign_name,
                linkedin_account_id=r.linkedin_account_id,
            )
            for r in rows
        ],
        variables=mappings_service.CHANNEL_VARIABLES,
    )


@router.get("", response_model=CampaignMappingsOut)
async def get_mappings(ctx: Tenant, db: TenantDB) -> CampaignMappingsOut:
    return mappings_out(await mappings_service.list_mappings(db, ctx))


@router.put("", response_model=CampaignMappingsOut)
async def replace_mappings(
    body: CampaignMappingsUpdate, ctx: AdminTenant, db: TenantDB
) -> CampaignMappingsOut:
    """Each campaign is checked against the provider's live campaign list."""
    return mappings_out(await mappings_service.replace_mappings(db, ctx, body.mappings))
