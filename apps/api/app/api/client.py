"""GET /client, PUT /client/profile, PUT /client/mode (ONB-01, ONB-03, ONB-07),
GET / PUT /client/ai-models (AI model per pipeline step, §7),
GET /client/plans, GET / PUT /client/plan (the client's plan)."""

from fastapi import APIRouter

from app.api.queueing import queue_sourcing
from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.models.client import Client
from app.schemas.ai_models import AIModelsOut, AIModelsUpdate
from app.schemas.client import ClientOverview, ClientProfileOut, ClientProfileUpdate, ModeUpdate
from app.schemas.plan import ClientPlanOut, PlanChoice, PlanOut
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


@router.post("/start", response_model=ClientOverview)
async def start(ctx: AdminTenant, db: TenantDB) -> ClientOverview:
    """Start LeadPilot: find leads now, then every day. 422 lists what is still missing."""
    client = await clients_service.start(db, ctx)
    queue_sourcing(str(ctx.client_id))
    return await _overview(db, ctx, client)


@router.post("/pause", response_model=ClientOverview)
async def pause(ctx: AdminTenant, db: TenantDB) -> ClientOverview:
    """Stop finding new leads (leads already in progress carry on)."""
    return await _overview(db, ctx, await clients_service.pause(db, ctx))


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


@router.get("/plans", response_model=list[PlanOut])
async def offered_plans(_: Tenant, db: TenantDB) -> list[PlanOut]:
    """The plans a client can choose."""
    return [PlanOut.model_validate(p) for p in await plans_service.list_plans(db, active_only=True)]


@router.put("/plan", response_model=ClientPlanOut)
async def choose_plan(body: PlanChoice, ctx: AdminTenant, db: TenantDB) -> ClientPlanOut:
    """Choose a plan (client admins). No payment step yet: it applies at once, and its
    quota, budget and AI models replace the client's."""
    await plans_service.assign_plan(ctx, body.plan_id, check_seats=True)
    return await plans_service.client_plan(db, ctx)
