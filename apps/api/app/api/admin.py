"""Platform-admin views and tools (ADM-01–03), platform admin only: health and costs
across clients, the platform's provider keys, and each client's sending setup."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.campaign_mappings import mappings_out
from app.core.db import system_session, tenant_session
from app.core.errors import NotFound, Unprocessable
from app.core.tenancy import TenantContext, TenantDB, require_role
from app.models.client import Client
from app.models.enums import IntegrationProvider, UserRole
from app.models.platform_credential import PlatformCredential
from app.schemas.admin import (
    ClientCostsOut,
    ClientHealthOut,
    ClientKeyOut,
    ClientKeyRemoved,
    ClientKeySaved,
    ClientSendingOut,
    CostsOut,
    PlatformKeyOut,
    PlatformKeySaved,
    WebhookSecretOut,
)
from app.schemas.campaign_mapping import CampaignMappingsOut, CampaignMappingsUpdate
from app.schemas.integration import CampaignOut, IntegrationSave
from app.schemas.plan import ClientPlanOut, PlanAssign, PlanIn, PlanOut
from app.services import admin as admin_service
from app.services import campaign_mappings as mappings_service
from app.services import credentials
from app.services import integrations as integrations_service
from app.services import plans as plans_service
from app.services.plans import client_plan

PlatformAdmin = Annotated[TenantContext, Depends(require_role(UserRole.PLATFORM_ADMIN))]

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/clients", response_model=list[ClientHealthOut])
async def clients(_: PlatformAdmin) -> list[ClientHealthOut]:
    """Every client with its pipeline health: failing pushes and webhooks, rejected keys,
    spend against budget, replies waiting."""
    return [ClientHealthOut.model_validate(h) for h in await admin_service.client_health()]


@router.get("/costs", response_model=CostsOut)
async def costs(
    _: PlatformAdmin,
    month: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
) -> CostsOut:
    """Spend per client and kind for a month (``YYYY-MM``, default this month, UTC)."""
    label, items, total = await admin_service.costs(month)
    return CostsOut(
        month=label, clients=[ClientCostsOut.model_validate(c) for c in items], total=total
    )


# ---------------------------------------------------------------- platform keys


def _platform_key_out(
    provider: IntegrationProvider, row: PlatformCredential | None
) -> PlatformKeyOut:
    return PlatformKeyOut(
        provider=provider,
        status=row.status if row else None,
        updated_at=row.updated_at if row else None,
        has_webhook_secret=bool(row and row.webhook_secret_hash),
        sends_webhooks=provider in credentials.WEBHOOK_PROVIDERS,
    )


@router.get("/platform-keys", response_model=list[PlatformKeyOut])
async def platform_keys(_: PlatformAdmin) -> list[PlatformKeyOut]:
    """The platform's provider keys every client runs on (keys are never returned)."""
    rows = {r.provider: r for r in await credentials.list_platform()}
    return [_platform_key_out(p, rows.get(p)) for p in credentials.PLATFORM_PROVIDERS]


@router.put("/platform-keys/{provider}", response_model=PlatformKeySaved)
async def save_platform_key(
    provider: IntegrationProvider, body: IntegrationSave, ctx: PlatformAdmin, db: TenantDB
) -> PlatformKeySaved:
    """Checks the key with the provider, then stores it encrypted for every client."""
    saved = await credentials.save_platform(db, ctx, provider, body.api_key)
    out = _platform_key_out(provider, saved.credential)
    return PlatformKeySaved(**out.model_dump(), webhook_secret=saved.webhook_secret)


@router.post("/platform-keys/{provider}/webhook-secret", response_model=WebhookSecretOut)
async def rotate_webhook_secret(
    provider: IntegrationProvider, ctx: PlatformAdmin, db: TenantDB
) -> WebhookSecretOut:
    secret = await credentials.rotate_platform_webhook_secret(db, ctx, provider)
    return WebhookSecretOut(webhook_secret=secret)


# ---------------------------------------------------------------- one client's sending


async def _acting_for(admin: TenantContext, client_id: UUID) -> tuple[TenantContext, Client]:
    """A context to work on ``client_id``'s data as this platform admin: RLS still limits
    every query to that client, and audit entries name the admin."""
    async with system_session() as db:
        client = await db.get(Client, client_id)
    if client is None:
        raise NotFound("Client not found")
    return TenantContext(client_id, admin.user_id, UserRole.PLATFORM_ADMIN), client


@router.get("/clients/{client_id}/sending", response_model=ClientSendingOut)
async def client_sending(client_id: UUID, admin: PlatformAdmin) -> ClientSendingOut:
    ctx, client = await _acting_for(admin, client_id)
    async with tenant_session(ctx) as db:
        keys = await credentials.resolve_all(db, client_id, IntegrationProvider)
        mappings = await mappings_service.list_mappings(db, ctx)
    return ClientSendingOut(
        client_id=client.id,
        name=client.name,
        keys=[
            ClientKeyOut(
                provider=p,
                owner=keys[p].owner if p in keys else None,
                status=keys[p].status if p in keys else None,
            )
            for p in IntegrationProvider
        ],
        webhook_urls={
            p.value: url
            for p in (*credentials.WEBHOOK_PROVIDERS, IntegrationProvider.SNITCHER)
            if (url := integrations_service.webhook_url(ctx, p))
        },
        mappings=mappings_out(mappings),
    )


def _client_key_provider(provider: IntegrationProvider) -> None:
    # Snitcher has no platform key: the platform admin sets each client's secret here.
    if provider not in (*credentials.PLATFORM_PROVIDERS, IntegrationProvider.SNITCHER):
        raise Unprocessable(f"{provider.value} is set by the client (Settings)")


@router.put("/clients/{client_id}/keys/{provider}", response_model=ClientKeySaved)
async def save_client_key(
    client_id: UUID, provider: IntegrationProvider, body: IntegrationSave, admin: PlatformAdmin
) -> ClientKeySaved:
    """Give one client its own key (e.g. its own HeyReach or Instantly workspace). It
    replaces the platform key for that client only. The key is checked first. A new
    workspace clears the channel's campaign: choose one from the new workspace."""
    _client_key_provider(provider)
    ctx, _ = await _acting_for(admin, client_id)
    async with tenant_session(ctx) as db:
        saved = await integrations_service.save_integration(db, ctx, provider, body.api_key)
    return ClientKeySaved(
        provider=provider,
        owner="client",
        status=saved.integration.status,
        webhook_secret=saved.webhook_secret,
        webhook_url=integrations_service.webhook_url(ctx, provider),
        campaign_cleared=saved.campaign_cleared,
    )


@router.delete("/clients/{client_id}/keys/{provider}", response_model=ClientKeyRemoved)
async def remove_client_key(
    client_id: UUID, provider: IntegrationProvider, admin: PlatformAdmin
) -> ClientKeyRemoved:
    """Drop the client's own key: it runs on the platform key again (its campaign for
    that channel is cleared, as it was in the client's workspace)."""
    _client_key_provider(provider)
    ctx, _ = await _acting_for(admin, client_id)
    async with tenant_session(ctx) as db:
        cleared = await integrations_service.remove_integration(db, ctx, provider)
    return ClientKeyRemoved(campaign_cleared=cleared)


@router.get("/clients/{client_id}/campaigns/{provider}", response_model=list[CampaignOut])
async def client_campaigns(
    client_id: UUID, provider: IntegrationProvider, admin: PlatformAdmin
) -> list[CampaignOut]:
    """Campaigns in the workspace this client sends from."""
    ctx, _ = await _acting_for(admin, client_id)
    async with tenant_session(ctx) as db:
        campaigns = await integrations_service.list_campaigns(db, ctx, provider)
    return [CampaignOut.model_validate(c.model_dump()) for c in campaigns]


@router.put("/clients/{client_id}/campaign-mappings", response_model=CampaignMappingsOut)
async def client_campaign_mappings(
    client_id: UUID, body: CampaignMappingsUpdate, admin: PlatformAdmin
) -> CampaignMappingsOut:
    """Each campaign is checked against the live campaign list of the client's workspace."""
    ctx, _ = await _acting_for(admin, client_id)
    async with tenant_session(ctx) as db:
        rows = await mappings_service.replace_mappings(db, ctx, body.mappings)
    return mappings_out(rows)


# ---------------------------------------------------------------- plans


async def _plans_out(db: AsyncSession) -> list[PlanOut]:
    counts = dict(
        (
            await db.execute(
                select(Client.plan_id, func.count())
                .where(Client.plan_id.is_not(None))
                .group_by(Client.plan_id)
            )
        ).all()
    )
    return [
        PlanOut.model_validate(p).model_copy(update={"clients": counts.get(p.id, 0)})
        for p in await plans_service.list_plans(db)
    ]


@router.get("/plans", response_model=list[PlanOut])
async def plans(_: PlatformAdmin) -> list[PlanOut]:
    """Every plan, offered or not, with how many clients are on it."""
    async with system_session() as db:
        return await _plans_out(db)


@router.post("/plans", response_model=PlanOut, status_code=201)
async def create_plan(body: PlanIn, ctx: PlatformAdmin, db: TenantDB) -> PlanOut:
    return PlanOut.model_validate(await plans_service.create_plan(db, ctx, body))


@router.put("/plans/{plan_id}", response_model=PlanOut)
async def update_plan(plan_id: UUID, body: PlanIn, ctx: PlatformAdmin, db: TenantDB) -> PlanOut:
    """Replaces the plan and re-applies it to every client on it."""
    plan = await plans_service.update_plan(db, ctx, plan_id, body)
    async with system_session() as sdb:
        return next(p for p in await _plans_out(sdb) if p.id == plan.id)


@router.put("/clients/{client_id}/plan", response_model=ClientPlanOut)
async def assign_plan(client_id: UUID, body: PlanAssign, admin: PlatformAdmin) -> ClientPlanOut:
    """Put a client on a plan (its quota, budget and AI models follow the plan)."""
    ctx, _ = await _acting_for(admin, client_id)
    await plans_service.assign_plan(ctx, body.plan_id)
    async with tenant_session(ctx) as db:
        return await client_plan(db, ctx)
