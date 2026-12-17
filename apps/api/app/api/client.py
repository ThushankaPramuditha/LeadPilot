"""GET /client, PUT /client/profile, PUT /client/mode (ONB-01, ONB-03, ONB-07)."""

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.models.client import Client
from app.schemas.client import ClientOverview, ClientProfileOut, ClientProfileUpdate, ModeUpdate
from app.services import clients as clients_service

router = APIRouter(prefix="/client", tags=["client"])


async def _overview(db: TenantDB, ctx: Tenant, client: Client) -> ClientOverview:
    return ClientOverview(
        profile=ClientProfileOut.model_validate(client),
        setup=await clients_service.setup_status(db, ctx, client),
    )


@router.get("", response_model=ClientOverview)
async def get_client(ctx: Tenant, db: TenantDB) -> ClientOverview:
    return await _overview(db, ctx, await clients_service.get_client(db, ctx))


@router.put("/profile", response_model=ClientOverview)
async def update_profile(
    body: ClientProfileUpdate, ctx: AdminTenant, db: TenantDB
) -> ClientOverview:
    return await _overview(db, ctx, await clients_service.update_profile(db, ctx, body))


@router.put("/mode", response_model=ClientOverview)
async def set_mode(body: ModeUpdate, ctx: AdminTenant, db: TenantDB) -> ClientOverview:
    return await _overview(db, ctx, await clients_service.set_mode(db, ctx, body.mode))
