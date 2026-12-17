"""Which HeyReach / Instantly campaign each channel pushes into (ONB-06).

Mappings are validated against the provider's campaign list when saved, so a typo
or a campaign from another account is caught now rather than at push time.
"""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.writing.schemas import EMAIL_VARIABLES, LINKEDIN_VARIABLES
from app.core import audit
from app.core.errors import Unprocessable
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.enums import Channel, IntegrationProvider
from app.providers.base import ExternalCampaign
from app.schemas.campaign_mapping import CampaignMappingIn
from app.services import integrations

CHANNEL_PROVIDER = {
    Channel.LINKEDIN: IntegrationProvider.HEYREACH,
    Channel.EMAIL: IntegrationProvider.INSTANTLY,
}

CHANNEL_VARIABLES: dict[Channel, list[str]] = {
    Channel.LINKEDIN: list(LINKEDIN_VARIABLES),
    Channel.EMAIL: list(EMAIL_VARIABLES),
}


async def list_mappings(db: AsyncSession, ctx: TenantContext) -> Sequence[CampaignMapping]:
    result = await db.scalars(
        select(CampaignMapping)
        .where(CampaignMapping.client_id == ctx.client_id)
        .order_by(CampaignMapping.channel)
    )
    return result.all()


def _account_for(item: CampaignMappingIn, campaign: ExternalCampaign) -> str | None:
    if item.channel != Channel.LINKEDIN:
        if item.linkedin_account_id:
            raise Unprocessable("linkedin_account_id applies to the LinkedIn channel only")
        return None
    accounts = campaign.account_ids
    if item.linkedin_account_id:
        if accounts and item.linkedin_account_id not in accounts:
            raise Unprocessable(
                f"LinkedIn account {item.linkedin_account_id} is not a sender on this campaign"
            )
        return item.linkedin_account_id
    if len(accounts) == 1:
        return accounts[0]
    if not accounts:
        raise Unprocessable("This HeyReach campaign has no LinkedIn sender account yet")
    raise Unprocessable("This campaign has several sender accounts; choose linkedin_account_id")


async def replace_mappings(
    db: AsyncSession, ctx: TenantContext, items: list[CampaignMappingIn]
) -> Sequence[CampaignMapping]:
    channels = [item.channel for item in items]
    if len(channels) != len(set(channels)):
        raise Unprocessable("Map each channel at most once")

    rows: list[CampaignMapping] = []
    for item in items:
        provider = CHANNEL_PROVIDER[item.channel]
        campaigns = {c.id: c for c in await integrations.list_campaigns(db, ctx, provider)}
        campaign = campaigns.get(item.external_campaign_id)
        if campaign is None:
            raise Unprocessable(
                f"Campaign {item.external_campaign_id} was not found in {provider.value}"
            )
        rows.append(
            CampaignMapping(
                client_id=ctx.client_id,
                channel=item.channel,
                external_campaign_id=campaign.id,
                external_campaign_name=campaign.name[:300],
                linkedin_account_id=_account_for(item, campaign),
            )
        )

    await db.execute(delete(CampaignMapping).where(CampaignMapping.client_id == ctx.client_id))
    db.add_all(rows)
    audit.record(
        db,
        ctx,
        "campaign_mappings.updated",
        target_type="campaign_mappings",
        details={
            "mappings": {
                r.channel.value: {
                    "campaign_id": r.external_campaign_id,
                    "linkedin_account_id": r.linkedin_account_id,
                }
                for r in rows
            }
        },
    )
    await db.commit()
    return await list_mappings(db, ctx)
