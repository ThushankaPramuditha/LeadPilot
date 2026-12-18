"""Platform-admin views across clients: health and costs (ADM-01–03). Platform admin only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.tenancy import TenantContext, require_role
from app.models.enums import UserRole
from app.schemas.admin import ClientCostsOut, ClientHealthOut, CostsOut
from app.services import admin as admin_service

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
