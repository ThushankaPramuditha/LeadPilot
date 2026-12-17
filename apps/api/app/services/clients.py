"""Client profile, mode and setup status (ONB-01, ONB-03-07)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.errors import NotFound, Unprocessable
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.client import Client
from app.models.enums import Channel, ClientMode
from app.models.integration import Integration
from app.schemas.client import ClientProfileUpdate, IcpProfile, SetupStatus


async def get_client(db: AsyncSession, ctx: TenantContext) -> Client:
    client = await db.scalar(select(Client).where(Client.id == ctx.client_id))
    if client is None:
        raise NotFound("Client not found")
    return client


def is_profile_complete(client: Client) -> bool:
    """Enough for research and writing: an offer and some description of who to target."""
    icp = IcpProfile.model_validate(client.icp or {})
    return bool((client.offer or "").strip()) and bool(
        icp.description.strip() or icp.titles or icp.industries
    )


async def update_profile(db: AsyncSession, ctx: TenantContext, body: ClientProfileUpdate) -> Client:
    client = await get_client(db, ctx)
    before = _snapshot(client)
    client.name = body.name.strip()
    client.offer = body.offer.strip() or None
    icp = body.icp.model_copy(
        update={
            field: _clean_list(getattr(body.icp, field))
            for field in ("pain_points", "titles", "seniorities", "industries", "locations")
        }
    )
    client.icp = icp.model_dump(mode="json")
    client.brand_voice = body.brand_voice.strip() or None
    client.banned_phrases = _clean_list(body.banned_phrases)
    client.score_threshold = body.score_threshold
    client.monthly_budget_usd = body.monthly_budget_usd
    client.daily_lead_quota = body.daily_lead_quota
    after = _snapshot(client)
    changed = sorted(k for k in after if after[k] != before[k])
    if changed:
        audit.record(
            db,
            ctx,
            "client.profile_updated",
            target_type="client",
            target_id=client.id,
            details={"fields": changed},
        )
    await db.commit()
    return client


def _snapshot(client: Client) -> dict[str, object]:
    return {
        "name": client.name,
        "offer": client.offer,
        "icp": client.icp,
        "brand_voice": client.brand_voice,
        "banned_phrases": client.banned_phrases,
        "score_threshold": client.score_threshold,
        "monthly_budget_usd": client.monthly_budget_usd,
        "daily_lead_quota": client.daily_lead_quota,
    }


async def set_mode(db: AsyncSession, ctx: TenantContext, mode: ClientMode) -> Client:
    client = await get_client(db, ctx)
    if mode == ClientMode.AUTOPILOT and not is_profile_complete(client):
        # Autopilot sends without human approval, so writing needs a real profile.
        raise Unprocessable("Complete the profile (offer and ideal customer) before autopilot")
    if client.mode != mode:
        audit.record(
            db,
            ctx,
            "client.mode_changed",
            target_type="client",
            target_id=client.id,
            details={"from": client.mode.value, "to": mode.value},
        )
    client.mode = mode
    await db.commit()
    return client


async def setup_status(db: AsyncSession, ctx: TenantContext, client: Client) -> SetupStatus:
    integrations = (
        await db.scalars(select(Integration).where(Integration.client_id == ctx.client_id))
    ).all()
    channels = set(
        (
            await db.scalars(
                select(CampaignMapping.channel).where(CampaignMapping.client_id == ctx.client_id)
            )
        ).all()
    )
    return SetupStatus(
        profile_complete=is_profile_complete(client),
        integrations={i.provider: i.status for i in integrations},
        linkedin_mapped=Channel.LINKEDIN in channels,
        email_mapped=Channel.EMAIL in channels,
    )


def _clean_list(items: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for item in items:
        text = item.strip()
        if text and text.casefold() not in seen:
            seen[text.casefold()] = text
    return list(seen.values())
