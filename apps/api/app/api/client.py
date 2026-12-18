"""GET /client, PUT /client/profile, PUT /client/mode (ONB-01, ONB-03, ONB-07),
GET / PUT /client/ai-models (AI model per pipeline step, §7)."""

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.models.client import Client
from app.schemas.ai_models import AIModelsOut, AIModelsUpdate
from app.schemas.client import ClientOverview, ClientProfileOut, ClientProfileUpdate, ModeUpdate
from app.schemas.plan import ClientPlanOut
from app.services import clients as clients_service
from app.services import plans as plans_service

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


@router.get("/ai-models", response_model=AIModelsOut)
async def get_ai_models(ctx: Tenant, db: TenantDB) -> AIModelsOut:
    """The model used for each pipeline step, with prices and typical usage per lead
    so the page can estimate the cost of a choice."""
    return clients_service.ai_models_overview(await clients_service.get_client(db, ctx))


@router.put("/ai-models", response_model=AIModelsOut)
async def set_ai_models(body: AIModelsUpdate, ctx: AdminTenant, db: TenantDB) -> AIModelsOut:
    """Choose a model per step (null = the .env default). Applies to new work only."""
    return clients_service.ai_models_overview(await clients_service.set_ai_models(db, ctx, body))


@router.get("/plan", response_model=ClientPlanOut)
async def get_plan(ctx: Tenant, db: TenantDB) -> ClientPlanOut:
    """The client's plan (null: none yet) and how much of it is used this month."""
    return await plans_service.client_plan(db, ctx)
